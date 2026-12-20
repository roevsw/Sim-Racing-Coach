"""A friend's lap as the reference for Graphs, Lines and the overlay.

A drive imported with another driver's name (`core.driver`: a `driver.json` beside the drive) is a
guest in the sessions folder: it never becomes the owner's best lap, ideal lap, progress row or
clean-up decision. The driver can still **choose** one whole valid timed lap of such a drive as the
reference the pages and the overlay measure against — the lap to learn from.

The choice is kept in the app's own state root, never in a drive:

    <state root>/friend-reference.json
    {"v": 1, "choices": [{"car": "...", "track": "...", "layout": "...",
                          "folder": "<drive folder name>", "lap": 12, "driver": "Alice"}]}

* **Per car, track and layout** (`laps.pb.identity`): the same choice applies to every drive of that
  car and track, and another track's drive does not see it.
* **Explicit**: nothing is automatic — there is no choice for a car and track until the driver picks
  one, and clearing it puts the pages back on their own reference lap.
* **A whole valid timed lap**: the lap must still be a `laps.pb.qualifying` row of its drive. A
  choice that no longer answers (the drive is gone, the lap was deleted or invalidated, the name
  file was removed, the lap file cannot be read) is **a sentence**, never a silent swap to another
  lap.
* **Read by the existing readers**: `analysis.timeloss` for the Graphs and Lines traces and the
  overlay's `Curve` for its numbers; nothing here parses a lap file itself.
* **The owner's numbers do not move**: this module writes only the settings file and the payloads a
  page or the overlay hands out; `laps.pb`, `analysis.theory`, `analysis.series` and
  `core.thinning` keep their own-driver rule untouched.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

#: The settings file in the app's state root. Not a cache: deleting `.cache` must not change the
#: reference the driver chose.
SETTINGS_FILE = "friend-reference.json"

#: Bumped when the file's shape changes; a file of another version is unreadable, not empty.
SETTINGS_VERSION = 1

#: The prefix of a flagged lap entry's `key` in the Graphs and Lines payloads, so a friend's lap
#: that carries the same number as a lap of the drive on screen never shares its identity.
KEY_PREFIX = "friend:"


@dataclass(frozen=True)
class Choice:
    """One friend's lap chosen for a car, track and layout."""

    folder: str
    lap: int
    driver: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {"folder": self.folder, "lap": int(self.lap), "driver": self.driver}


@dataclass(frozen=True)
class FriendLap:
    """The resolved friend's lap: its drive, its lap row and the name the page prints."""

    folder: Path
    lap: int
    driver: str
    session_id: str
    time_s: float
    date_utc: str
    conditions: dict[str, Any]
    source: str
    row: dict[str, Any]

    @property
    def key(self) -> str:
        """A value unique within one payload: `friend:<session id>:<lap>`."""
        return f"{KEY_PREFIX}{self.session_id}:{self.lap}"

    @property
    def name(self) -> str:
        """What a heading or a sentence calls this lap: `Alice's lap 12`."""
        return f"{self.driver}'s lap {self.lap}"

    @property
    def label(self) -> str:
        """The full choice in the picker: driver, lap, clock and date."""
        from laps.pb import _clock, _short_date

        when = _short_date(self.date_utc)
        tail = f" · {when}" if when and when != "date unknown" else ""
        return f"{self.driver} · lap {self.lap} · {_clock(self.time_s)}{tail}"


@dataclass(frozen=True)
class Settings:
    """What the settings file holds, and the sentence when it could not be read."""

    choices: dict[tuple[str, str, str], Choice]
    problem: str | None = None


def _identity(car: object, track: object, layout: object) -> tuple[str, str, str]:
    return (str(car or ""), str(track or ""), str(layout or ""))


def identity_of(payload: Mapping[str, Any] | None) -> tuple[str, str, str]:
    """The car, track and layout of a report or summary dict (`laps.pb.identity`'s own rule)."""
    from laps import pb as pb_mod

    return pb_mod.identity(dict(payload or {}))


def settings_path() -> Path:
    """Where the driver's friend-reference choices live: `<state root>/friend-reference.json`."""
    from core import state

    return Path(state.state_root()) / SETTINGS_FILE


def _clean_entry(payload: object) -> tuple[tuple[str, str, str], Choice] | None:
    """One stored choice, or None when it does not state a drive, a lap and an identity."""
    if not isinstance(payload, Mapping):
        return None
    folder = str(payload.get("folder") or "").strip()
    if not folder or Path(folder).name != folder or folder in (".", ".."):
        return None
    try:
        lap = int(payload.get("lap"))
    except (TypeError, ValueError):
        return None
    if lap <= 0:
        return None
    key = _identity(payload.get("car"), payload.get("track"), payload.get("layout"))
    if not key[0] or not key[1]:
        return None
    return key, Choice(folder=folder, lap=lap, driver=str(payload.get("driver") or "").strip())


def read_settings(path: str | Path | None = None) -> Settings:
    """The stored choices, or an empty set and the sentence when the file cannot be read.

    Never raises: the overlay's plan build and every page read this. A file that is not this
    version, or that is not JSON, is reported in `problem` — never read as "no choice" silently —
    and a single malformed entry is reported while the other entries still stand.
    """
    target = Path(path) if path is not None else settings_path()
    from core.session import read_json

    try:
        # waits out the instant another window is replacing it, and takes the mark Notepad adds
        payload = read_json(target)
    except FileNotFoundError:
        return Settings({})
    except OSError as exc:
        return Settings({}, "the friend-reference settings file cannot be read "
                            f"({type(exc).__name__})")
    except (ValueError, RecursionError):
        return Settings({}, "the friend-reference settings file is damaged (it is not JSON)")
    if not isinstance(payload, Mapping):
        return Settings({}, "the friend-reference settings file is not a JSON object")
    if payload.get("v") != SETTINGS_VERSION:
        return Settings({}, f"the friend-reference settings file is version {payload.get('v')!r}; "
                            f"this build reads version {SETTINGS_VERSION}")
    raw = payload.get("choices")
    if raw is None:
        raw = []
    if not isinstance(raw, list):
        return Settings({}, "the friend-reference settings file's choices are not a list")
    choices: dict[tuple[str, str, str], Choice] = {}
    bad = 0
    for item in raw:
        parsed = _clean_entry(item)
        if parsed is None:
            bad += 1
            continue
        key, choice = parsed
        choices[key] = choice
    problem = None
    if bad:
        problem = (f"the friend-reference settings file has {bad} choice(s) it cannot read; "
                   "the others still stand")
    return Settings(choices, problem)


def _write_all(choices: Mapping[tuple[str, str, str], Choice], path: str | Path | None) -> None:
    target = Path(path) if path is not None else settings_path()
    entries = [{"car": car, "track": track, "layout": layout, **choice.as_dict()}
               for (car, track, layout), choice in sorted(choices.items())]
    from core.session import write_json_atomic

    try:
        write_json_atomic(target, {"v": SETTINGS_VERSION, "choices": entries})
    except OSError:
        for left in target.parent.glob(f"{target.name}.*.tmp"):     # no half file stays behind
            try:
                left.unlink()
            except OSError:
                pass
        raise


def write_choice(car: object, track: object, layout: object, folder: object, lap: object,
                 driver: object = "", path: str | Path | None = None) -> Choice:
    """Save one choice for a car, track and layout. Raises `ValueError` on a value it cannot use."""
    key = _identity(car, track, layout)
    if not key[0] or not key[1]:
        raise ValueError("a friend's lap can only be chosen for a car and a track")
    name = str(folder or "").strip()
    if not name or Path(name).name != name or name in (".", ".."):
        raise ValueError("the choice must name one drive folder, not a path")
    try:
        number = int(lap)
    except (TypeError, ValueError):
        raise ValueError("the lap number must be a whole number") from None
    if number <= 0:
        raise ValueError("the lap number must be one or more")
    held = read_settings(path)
    if held.problem:
        # the whole file is written again: what could not be read would be lost without a word
        raise ValueError(f"{held.problem}; nothing was changed")
    choice = Choice(folder=name, lap=number, driver=str(driver or "").strip())
    choices = dict(held.choices)
    choices[key] = choice
    _write_all(choices, path)
    return choice


def clear_choice(car: object, track: object, layout: object,
                 path: str | Path | None = None) -> bool:
    """Forget the choice for a car, track and layout; answers whether one was there to clear."""
    key = _identity(car, track, layout)
    target = Path(path) if path is not None else settings_path()
    held = read_settings(target)
    if held.problem:
        raise ValueError(f"{held.problem}; nothing was changed")
    choices = dict(held.choices)
    if key not in choices:
        return False
    del choices[key]
    if choices:
        _write_all(choices, target)
    else:
        try:
            target.unlink()
        except FileNotFoundError:
            pass
    return True


def settings_stamp(path: str | Path | None = None) -> tuple[int, int] | None:
    """`(size, mtime_ns)` of the settings file, or None — what the overlay compares for a change."""
    target = Path(path) if path is not None else settings_path()
    try:
        stat = target.stat()
    except OSError:
        return None
    return (int(stat.st_size), int(stat.st_mtime_ns))


def choice_for(car: object, track: object, layout: object, *,
               path: str | Path | None = None) -> tuple[Choice | None, str | None]:
    """The stored choice for this car, track and layout, and any settings-file problem."""
    held = read_settings(path)
    return held.choices.get(_identity(car, track, layout)), held.problem


# --------------------------------------------------------------------------------- the pool's laps
def candidates(folders: Iterable[str | Path],
               identity: Sequence[str]) -> list[dict[str, Any]]:
    """Every whole valid timed lap of another driver's drive for one car, track and layout.

    Only drives named by `core.driver` are offered: the owner's own drives are the reference the
    pages already have, and a drive whose name cannot be read competes with nobody. One drive is
    one candidate (`laps.pb.one_copy`): when the friend recorded both windows, the native copy is
    the one listed, because it carries the positions the Lines tab draws.
    """
    from core import driver as core_driver
    from core.session import summary
    from laps import pb as pb_mod

    wanted = tuple(str(part or "") for part in identity)
    pairs: list[tuple[Path, dict[str, Any]]] = []
    names: dict[str, str] = {}
    for folder in folders:
        folder = Path(folder)
        who, why = core_driver.read(folder)
        if why or not who or core_driver.is_owner_name(who):
            continue
        try:
            answer = summary(folder)
        except Exception:                      # a folder that cannot be read is not a candidate
            continue
        if not isinstance(answer, dict) or tuple(pb_mod.identity(answer)) != wanted:
            continue
        names[str(folder)] = who
        pairs.append((folder, answer))
    out: list[dict[str, Any]] = []
    for folder, answer in pb_mod.one_copy(pairs):
        driver_name = names.get(str(folder)) or str(answer.get("driver") or "")
        for row in pb_mod.qualifying(answer):
            lap = int(row.get("number") or 0)
            if lap <= 0:
                continue
            time_s = float(row["time_s"])
            label = FriendLap(folder=folder, lap=lap, driver=driver_name,
                              session_id=str(answer.get("session_id") or folder.name),
                              time_s=time_s, date_utc=str(answer.get("date_utc") or ""),
                              conditions=dict(row.get("conditions") or {}),
                              source=str(answer.get("source") or ""), row=dict(row)).label
            out.append({"folder": folder.name, "lap": lap, "driver": driver_name,
                        "time_s": time_s, "date_utc": str(answer.get("date_utc") or ""),
                        "session_id": str(answer.get("session_id") or folder.name),
                        "label": label,
                        "value": f"{folder.name}|{lap}"})
    out.sort(key=lambda item: (item["driver"].lower(), item["time_s"], item["folder"], item["lap"]))
    return out


# ------------------------------------------------------------------------------------- resolving
def resolve(choice: Choice | None, *, sessions_dir: str | Path,
            identity: Sequence[str]) -> tuple[FriendLap | None, str]:
    """The friend's lap as the pages and the overlay read it, or the sentence saying why not.

    The second answer is `""` only when a `FriendLap` was returned. Every failure is a sentence the
    driver can read: no choice, a drive that is gone, a name that is no longer another driver's, a
    different car or track, a lap that is not a whole valid timed lap any more, or no lap file.
    """
    from core import driver as core_driver
    from core.session import summary
    from laps import columns, pb as pb_mod

    wanted = tuple(str(part or "") for part in identity)
    what = " ".join(part for part in wanted if part) or "this car and track"
    if choice is None:
        return None, f"no friend's lap is chosen for {what}"
    name = str(choice.folder or "")
    if not name or Path(name).name != name or name in (".", ".."):
        return None, "the chosen friend's lap does not name a drive in the sessions folder"
    folder = Path(sessions_dir) / name
    if not (folder / "session.json").is_file():
        return None, f"the chosen friend's drive {name} is no longer in the sessions folder"
    who, why = core_driver.read(folder)
    if why:
        return None, f"the chosen friend's drive {name} cannot say whose it is: {why}"
    if not who or core_driver.is_owner_name(who):
        return None, f"the chosen drive {name} is now your own drive, not a friend's"
    try:
        answer = summary(folder)
    except Exception as exc:                  # an unreadable drive is a sentence, not a crash
        return None, (f"the chosen friend's drive {name} could not be read "
                      f"({type(exc).__name__}: {exc})")
    theirs = tuple(pb_mod.identity(answer or {}))
    if theirs != wanted:
        other = " ".join(part for part in theirs if part) or "another car and track"
        return None, f"the chosen lap is for {other}, not {what}"
    rows = pb_mod.qualifying(answer or {})
    row = next((item for item in rows if int(item.get("number") or 0) == int(choice.lap)), None)
    if row is None:
        return None, f"lap {int(choice.lap)} of {name} is no longer a whole valid timed lap"
    numbers = set()
    for path in columns.lap_files(folder):
        digits = "".join(char for char in path.stem if char.isdigit())
        if digits:
            numbers.add(str(int(digits)))
    if str(int(choice.lap)) not in numbers:
        return None, f"lap {int(choice.lap)} of {name} has no lap file on disk"
    return FriendLap(folder=folder, lap=int(choice.lap), driver=who,
                     session_id=str(answer.get("session_id") or folder.name),
                     time_s=float(row["time_s"]),
                     date_utc=str(answer.get("date_utc") or ""),
                     conditions=dict(row.get("conditions") or {}),
                     source=str(answer.get("source") or ""), row=dict(row)), ""


def read_trace(friend: FriendLap) -> tuple[Any | None, str]:
    """One lap's trace through `analysis.timeloss`, or a sentence when it cannot be read."""
    from analysis import timeloss

    try:
        loaded = timeloss.load_chart_laps(friend.folder, [friend.lap])
    except Exception as exc:                  # a lap file that cannot be read is an answer
        return None, (f"the chosen friend's lap could not be read "
                      f"({type(exc).__name__}: {exc})")
    trace = next((item for item in loaded.traces if int(item.number) == int(friend.lap)), None)
    if trace is None or len(getattr(trace, "s", ()) or ()) < 2:
        return None, "the chosen friend's lap file holds no rows to compare with"
    return trace, ""


# --------------------------------------------------------------------------------------- payloads
def _zero_delta(trace: Any, grid: Sequence[float]) -> list[float | None]:
    """The reference's own gap: zero wherever the lap has a time, never a made-up zero elsewhere."""
    from analysis import charts

    return charts._delta(trace, trace, list(grid))


def series_entry(friend: FriendLap, trace: Any) -> dict[str, Any]:
    """One `distance_series()` lap for the friend's lap: its own samples, its gap against itself."""
    from analysis import charts

    grid = charts._grid(trace)
    return {
        "number": friend.lap,
        "distance_m": [round(distance, 1) for distance in grid],
        "delta_s": _zero_delta(trace, grid),
        "channels": {name: charts._channel_at(trace, name, grid) for name in charts.CHANNELS},
        "friend": True,
        "key": friend.key,
        "name": friend.name,
        "label": friend.name,
        "session_id": friend.session_id,
        "folder": str(friend.folder),
        "driver": friend.driver,
        "time_s": friend.time_s,
        "date_utc": friend.date_utc,
    }


def line_entry(friend: FriendLap, trace: Any) -> dict[str, Any] | None:
    """One `lines()` lap for the friend's lap, or None when its recording carries no positions."""
    from analysis import charts

    grid = charts._grid(trace)
    xs = charts._channel_at(trace, "x_m", grid)
    zs = charts._channel_at(trace, "z_m", grid)
    if not any(value is not None for value in xs) or not any(value is not None for value in zs):
        return None
    return {
        "number": friend.lap,
        "x_m": [round(value, 1) if value is not None else None for value in xs],
        "z_m": [round(value, 1) if value is not None else None for value in zs],
        "distance_m": [round(distance, 1) for distance in grid],
        "offset_m": [0.0 if x is not None and z is not None else None for x, z in zip(xs, zs)],
        "friend": True,
        "key": friend.key,
        "name": friend.name,
        "label": friend.name,
        "session_id": friend.session_id,
        "folder": str(friend.folder),
        "driver": friend.driver,
        "time_s": friend.time_s,
        "date_utc": friend.date_utc,
    }


def replay_entry(friend: FriendLap) -> dict[str, Any] | None:
    """The friend's lap clock on the points its line is drawn on, or None when there is no clock."""
    from analysis import charts

    try:
        payload = charts.replay_times(friend.folder, [friend.lap])
    except Exception:                         # a lap that cannot be read adds no dot
        return None
    row = next((item for item in payload.get("laps") or []
                if int(item.get("number") or 0) == int(friend.lap)), None)
    clocks = (row or {}).get("t_s")
    if not clocks:
        return None
    return {"number": friend.lap, "t_s": clocks, "friend": True, "key": friend.key,
            "name": friend.name, "label": friend.name, "session_id": friend.session_id,
            "folder": str(friend.folder), "driver": friend.driver, "time_s": friend.time_s}


def apply_series(series: dict, friend: FriendLap, trace: Any) -> dict:
    """The Graphs payload with the friend's lap as its reference and drawn as one more lap."""
    out = dict(series)
    out["laps"] = list(series.get("laps") or []) + [series_entry(friend, trace)]
    out["reference"] = friend.lap
    out["reference_foreign"] = True
    out["reference_key"] = friend.key
    out["reference_name"] = friend.name
    return out


def apply_lines(geometry: dict, friend: FriendLap, trace: Any) -> dict:
    """The Lines payload measured against the friend's lap, with the friend's line on the map."""
    out = dict(geometry)
    entry = line_entry(friend, trace)
    if entry is not None:
        out["laps"] = list(geometry.get("laps") or []) + [entry]
    out["reference"] = friend.lap
    out["reference_foreign"] = True
    out["reference_key"] = friend.key
    out["reference_name"] = friend.name
    return out


def apply_replay(replay: dict, friend: FriendLap) -> dict:
    """The replay payload with the friend's dot added, when its line and clock exist."""
    entry = replay_entry(friend)
    if entry is None:
        return replay
    out = dict(replay)
    out["laps"] = list(replay.get("laps") or []) + [entry]
    out["friend_key"] = friend.key
    out["friend_name"] = friend.name
    return out


def time_went(report: dict, friend: FriendLap, folder: str | Path,
              lap: int | None = None) -> dict[str, Any] | None:
    """`analysis.pbcompare`'s corner breakdown of one lap measured against the friend's lap.

    The measurement is the module's own (`pb_time_went` → `analysis.timeloss.compare`), not a second
    corner comparison; only the yardstick's name in the page's sentence changes.
    """
    from analysis import pbcompare
    from laps.pb import PersonalBest

    if friend is None or lap is None:
        return None
    yardstick = PersonalBest(session_id=friend.session_id, folder=friend.folder, lap=friend.lap,
                             time_s=friend.time_s, date_utc=friend.date_utc,
                             conditions=dict(friend.conditions), source=friend.source,
                             same_conditions=True, driver=friend.driver)
    try:
        went = pbcompare.pb_time_went(report, yardstick, folder=folder, lap=int(lap), limit=0,
                                      table_from="lap", uncharted=True)
    except Exception as exc:                  # a comparison that fails is a sentence, never a 500
        return {"rows": [], "total_s": None, "name": friend.name,
                "kind_name": "your friend's lap",
                "conditions": None, "caveat": None,
                "note": f"the friend's lap could not be measured against this lap "
                        f"({type(exc).__name__})",
                "reference_lap": report.get("reference_lap"), "table_from": None,
                "withheld": False, "total_note": None}
    return {"rows": (went or {}).get("rows") or [],
            "total_s": ((went or {}).get("summary") or {}).get("total_s"),
            "name": friend.name,
            "kind_name": "your friend's lap",
            "conditions": (went or {}).get("conditions_sentence"),
            "caveat": (went or {}).get("caveat"),
            "note": (went or {}).get("note"),
            "reference_lap": report.get("reference_lap"),
            "table_from": (went or {}).get("table_from"),
            "withheld": bool((went or {}).get("withheld")),
            "total_note": (went or {}).get("total_note")}
