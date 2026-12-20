"""Whose drive each session folder is: a driver's name kept **beside** the drive, never inside it.

The driver compares laps within one car, track and layout, and the all-time best, the ideal lap, the
progress table and the automatic clean-up all read the sessions folder as one pool. Nothing in a
recording says who drove it, so a drive somebody shared became part of the owner's pool and a
friend's quicker lap could be the owner's all-time best.

The name lives in a small JSON sidecar in the drive folder, `driver.json`:

    {"v": 1, "driver": "Alice"}

* **A drive with no `driver.json` belongs to the owner** — every drive recorded on this PC, and every
  drive recorded before the sidecar existed. Nothing is written into a drive that is already there,
  so installing this changes no drive and no stored record (`laps.facts.drive_key` names
  `session.json`, `raw.csv.gz` and the lap files, and stays as it was).
* **A named drive belongs to that driver.** Comparisons, pairing and the stored record's twin fold
  are kept within one driver (`key`), so another driver's lap stays out of the owner's numbers.
* **The owner may have a name too** (`owner-name.json` in the app's folder): a drive that carries it is
  the owner's drive, with the name still on it. On another PC the same drive is that person's.
* **A `driver.json` that exists but cannot be read is not the owner.** A failure must never look
  like a success: such a drive gets a key of its own (`UNREADABLE_PREFIX`), so it competes with
  nobody — not the owner, not a named driver — and a page can say the name is unreadable.

The sidecar is a plain file in the session folder, so Export carries it (a drive shared onward keeps
its driver), Import extracts it, and a backup of `sessions/` keeps it with the drive. `core.profiles`
keeps the list of drivers on this PC and which one is active; a new recording gets the active
profile's name through `write_new` (the recorder's creation path, never an existing drive).

    python -m core.driver <session folder>            # print whose drive it is
    python -m core.driver <session folder> "Alice"    # name it ("" clears the name)
"""

from __future__ import annotations

import json
import time
import unicodedata
from pathlib import Path
from typing import Any, Iterable

#: The file's name inside a session folder. Not in `session.json`: a stored drive record is refused
#: when the drive's own files change, and a name beside the drive keeps the record's key as it was.
DRIVER_JSON = "driver.json"

#: Bumped when the sidecar's shape changes; a file of another version is unreadable, not the owner.
DRIVER_VERSION = 1

#: A name file another program has open for a moment is asked again before it is called unreadable.
READ_TRIES, READ_WAIT_S = 3, 0.02

#: What a name picked on the import form may hold. Long enough for "Firstname Lastname (team)".
MAX_NAME_CHARS = 60

#: The owner's key: a drive with no name file, or one that states no name.
OWNER = ""

#: A drive whose `driver.json` cannot be read gets a key no valid name can equal: the prefix and the
#: folder's own name, so it compares with nothing — never silently with the owner.
UNREADABLE_PREFIX = "\x00unreadable:"

#: The owner's own name, in the app's state root: `{"v": 1, "name": "Alice"}`. No file: no name.
OWNER_FILE = "owner-name.json"

#: The last `OWNER_FILE` read: `(path, size, mtime_ns)` and `(name, why)`.
_OWNER_MEMO: tuple[tuple[str, int, int], tuple[str, str]] | None = None

#: `(path, size, mtime_ns)` -> `(name, why)`, so a page that asks about every drive in the pool reads
#: each sidecar once while nothing has changed. Cleared on every write and bounded like the other
#: small memo tables.
_MEMO: dict[tuple[str, int, int], tuple[str, str | None]] = {}
_MEMO_MAX = 4096


def clean(value: Any) -> str:
    """One line of text: control characters out, whitespace runs collapsed, ends trimmed.

    A name is printed on a page, so a newline or a tab in it must not become markup or a second
    line; `" ".join(...split())` is the whole normalisation and is idempotent.
    """
    text = str(value or "")
    text = "".join(" " if char.isspace() else char for char in text
                   if char.isprintable() or char.isspace())
    return " ".join(text.split())


def problem(value: Any) -> str | None:
    """Why this name cannot be recorded, or None when it can — one sentence for the page."""
    name = clean(value)
    if len(name) > MAX_NAME_CHARS:
        return (f"the driver name is {len(name)} characters long; at most {MAX_NAME_CHARS} "
                f"are kept")
    return None


def same_name(left: Any, right: Any) -> bool:
    """Do two names read as one person's: `Alice` and `ALICE`, however an accent is written?"""
    return (unicodedata.normalize("NFC", clean(left)).casefold()
            == unicodedata.normalize("NFC", clean(right)).casefold())


def owner_path() -> Path:
    from core import state

    return Path(state.state_root()) / OWNER_FILE


def owner_name_with_problem() -> tuple[str, str]:
    """`(the owner's name, why it could not be read)`. Asked once per request (`core.session.one_walk`)."""
    from core import session as core_session

    walk = core_session.current_walk()
    memo = walk.memo.setdefault("driver.owner", {}) if walk is not None else {}
    if "answer" not in memo:
        memo["answer"] = _owner_on_disk()
    return memo["answer"]


def _owner_on_disk() -> tuple[str, str]:
    global _OWNER_MEMO
    path = owner_path()
    try:
        stat = path.stat()
    except FileNotFoundError:
        return "", ""
    except OSError as exc:
        return "", f"your own name could not be read ({type(exc).__name__})"
    mark = (str(path), stat.st_size, stat.st_mtime_ns)
    held = _OWNER_MEMO
    if held is not None and held[0] == mark:
        return held[1]
    from core.session import read_json

    try:
        payload = read_json(path)
        name = clean(payload.get("name")) if payload.get("v") == DRIVER_VERSION else ""
        answer = (name, "") if name and problem(name) is None else ("", f"{OWNER_FILE} names nobody")
    except OSError as exc:
        return "", f"your own name could not be read ({type(exc).__name__})"
    except (ValueError, AttributeError, RecursionError):
        answer = ("", f"{OWNER_FILE} is damaged, so drives with your name count as another driver's")
    _OWNER_MEMO = (mark, answer)
    return answer


def is_owner_name(name: Any) -> bool:
    """Is this the name the owner gave as their own?"""
    if not clean(name):
        return False                             # most drives: nothing is looked up for them
    mine = owner_name_with_problem()[0]
    return bool(mine) and same_name(name, mine)


def set_owner_name(name: Any) -> str:
    """Keep the owner's own name, or take it away with an empty one. No drive folder is touched."""
    global _OWNER_MEMO
    cleaned = unicodedata.normalize("NFC", clean(name))
    why = problem(cleaned)
    if why is not None:
        raise ValueError(f"{why}; nothing was changed")
    if cleaned:
        from core.session import write_json_atomic

        write_json_atomic(owner_path(), {"v": DRIVER_VERSION, "name": cleaned})
    else:
        owner_path().unlink(missing_ok=True)
    _OWNER_MEMO = None
    _forget_walk_memo()
    return cleaned


def stamp(folder: str | Path) -> tuple[int, ...] | None:
    """The identity of whose drive this is: `driver.json`'s own, and whether its name is the owner's.

    None for a drive without a name file, whatever the owner is called: such a drive, and everything
    kept about it, stays as it is when the owner takes a name.
    """
    mark = _file_stamp(folder)
    if mark is not None and is_owner_name(read(folder)[0]):
        return (*mark, 1)
    return mark


def _file_stamp(folder: str | Path) -> tuple[int, int] | None:
    """`driver.json`'s `(size, mtime_ns)`, or None when the drive has none.

    Asked once per folder per request (`core.session.one_walk`): `laps.pb._native_signature` loops
    the pool once per folder it answers, and every page that lists drives asks whose each one is,
    so a plain `stat` per ask would make one History render cost the square of the pool again. The
    walk's memo is the one the rest of the request reads, like `core.session._folder_key`.
    """
    from core import session as core_session

    walk = core_session.current_walk()
    if walk is not None:
        memo = walk.memo.setdefault("driver.stamp", {})
        key = str(folder)
        if key in memo:
            return memo[key]
        answer = _stamp_on_disk(folder)
        memo[key] = answer
        return answer
    return _stamp_on_disk(folder)


def _stamp_on_disk(folder: str | Path) -> tuple[int, int] | None:
    """`_file_stamp`'s answer as `driver.json` is on disk, right now."""
    try:
        stat = (Path(folder) / DRIVER_JSON).stat()
    except OSError:
        return None
    return (stat.st_size, stat.st_mtime_ns)


def _forget_walk_memo() -> None:
    """Drop what this request's walk remembered about driver names, after one was written."""
    from core import session as core_session

    walk = core_session.current_walk()
    if walk is not None:
        walk.memo.pop("driver.stamp", None)
        walk.memo.pop("driver.owner", None)


def read(folder: str | Path) -> tuple[str, str | None]:
    """`(name, why_unreadable)` from `folder/driver.json`; `("", None)` when there is no file.

    The file is the only source. A missing file is the owner's drive; a file that cannot be read,
    is not this version, or names nobody is reported in the second answer and never read as the
    owner's.
    """
    size_mtime = _file_stamp(folder)
    if size_mtime is None:
        return "", None
    path = Path(folder) / DRIVER_JSON
    key = (str(path), size_mtime[0], size_mtime[1])
    held = _MEMO.get(key)
    if held is not None:
        return held
    try:
        for attempt in range(READ_TRIES):
            try:
                text = path.read_text(encoding="utf-8")
                break
            except PermissionError:
                if attempt + 1 == READ_TRIES:
                    raise
                time.sleep(READ_WAIT_S)
        payload = json.loads(text)
    except OSError as exc:
        # another program has it open for a moment: said now, and asked again next time
        return "", f"its {DRIVER_JSON} cannot be read ({type(exc).__name__}: {exc})"
    except (ValueError, RecursionError) as exc:
        answer = ("", f"its {DRIVER_JSON} cannot be read ({type(exc).__name__}: {exc})")
    else:
        if not isinstance(payload, dict):
            answer = ("", f"its {DRIVER_JSON} is not a JSON object")
        elif payload.get("v") != DRIVER_VERSION:
            answer = ("", f"its {DRIVER_JSON} is version {payload.get('v')!r}; this build reads "
                          f"version {DRIVER_VERSION}")
        else:
            name = clean(payload.get("driver"))
            answer = (name, None) if name else ("", f"its {DRIVER_JSON} names no driver")
    if len(_MEMO) >= _MEMO_MAX:
        _MEMO.clear()
    _MEMO[key] = answer
    return answer


def write(folder: str | Path, name: Any) -> str:
    """Write the name beside the drive and return it; an empty name removes the sidecar.

    Returns the cleaned name. Raises `OSError` when the file cannot be written — the caller says so
    rather than reporting a name that is not on disk. Never touches `session.json` or any lap file,
    so the drive's stored records stay this build's answer (`laps.facts.drive_key` does not name
    this file).
    """
    folder = Path(folder)
    cleaned = clean(name)
    why = problem(cleaned)
    if why is not None:
        raise ValueError(why)
    path = folder / DRIVER_JSON
    if not cleaned:
        try:
            path.unlink()
        except FileNotFoundError:
            pass
        _MEMO.clear()
        _forget_walk_memo()
        return ""
    from core.session import write_json_atomic

    write_json_atomic(path, {"v": DRIVER_VERSION, "driver": cleaned})
    _MEMO.clear()
    _forget_walk_memo()
    return cleaned


def write_new(folder: str | Path, name: Any) -> str:
    """Write the name beside a drive folder that was **just created**, and return it.

    The recording path's one write (`core.profiles.name_new_drive`, called by
    `ingest.recorder.Recorder` when the folder is made): a folder that already holds a drive
    (`session.json`) or a name file is refused with `FileExistsError`, so this can never rewrite an
    existing drive. An empty name writes nothing and answers `""`.
    """
    folder = Path(folder)
    cleaned = clean(name)
    why = problem(cleaned)
    if why is not None:
        raise ValueError(why)
    if not cleaned:
        return ""
    if (folder / DRIVER_JSON).exists() or (folder / "session.json").exists():
        raise FileExistsError(f"{folder.name} already holds a drive; its name was not changed")
    from core.session import write_json_atomic

    write_json_atomic(folder / DRIVER_JSON, {"v": DRIVER_VERSION, "driver": cleaned})
    _MEMO.clear()
    _forget_walk_memo()
    return cleaned


def put_back(folder: str | Path, held: bytes | None) -> None:
    """Leave `driver.json` as it was before a `write`: these bytes, or no file. Raises `OSError`."""
    path = Path(folder) / DRIVER_JSON
    if held is None:
        path.unlink(missing_ok=True)
    else:
        path.write_bytes(held)
    _MEMO.clear()
    _forget_walk_memo()


def key(folder: str | Path) -> str:
    """The driver key a drive is compared within: `""` (owner), a name, or an unreadable key.

    This is the one value `laps.pb`, `analysis.theory`, `analysis.series` and the History badges
    compare, so two places cannot disagree about whose drive a lap is.
    """
    name, why = read(folder)
    if why:
        return UNREADABLE_PREFIX + Path(folder).name
    return OWNER if is_owner_name(name) else name


def written_name(folder: str | Path) -> str:
    """The name on a drive, the owner's own included; "" when it has none or it cannot be read."""
    return read(folder)[0]


def words(folder: str | Path) -> str:
    """`phrase` for a drive's folder; on the owner's own drive with a name it says that it is theirs."""
    whose = key(folder)
    if whose == OWNER and written_name(folder):
        return f"driver: {written_name(folder)} (you)"
    return phrase(whose)


def unreadable(driver_key: str) -> bool:
    """Is this key the key of a drive whose name file could not be read?"""
    return str(driver_key).startswith(UNREADABLE_PREFIX)


def label(driver_key: str) -> str:
    """What a page prints for one driver key: `""` for the owner's own drive, else the name."""
    driver_key = str(driver_key or "")
    if not driver_key:
        return ""
    if unreadable(driver_key):
        return f"a name Sim Coach cannot read ({driver_key[len(UNREADABLE_PREFIX):]})"
    return driver_key


def phrase(driver_key: str) -> str:
    """The words a History line or a session header prints, or `""` for the owner's own drive."""
    driver_key = str(driver_key or "")
    if not driver_key:
        return ""
    if unreadable(driver_key):
        return f"driver name cannot be read ({driver_key[len(UNREADABLE_PREFIX):]})"
    return f"driver: {driver_key}"


def same_driver(folders: Iterable[str | Path], driver_key: str) -> list[Path]:
    """The folders whose drive belongs to `driver_key` — the pool one driver's laps compare within.

    `driver_key` is `key(folder)`'s answer (or `OWNER` for the owner). A folder whose name file is
    unreadable has a key of its own and is returned only for that key.
    """
    return [Path(folder) for folder in folders if key(folder) == driver_key]


def _main(argv: list[str]) -> int:
    import sys

    if not argv:
        print(__doc__.strip().splitlines()[-1].strip())
        return 2
    folder = Path(argv[0])
    if len(argv) > 1:
        want = argv[1]
        why = problem(want)
        if why is not None:
            print(f"refused: {why}", file=sys.stderr)
            return 1
        try:
            written = write(folder, want)
        except OSError as exc:
            print(f"refused: {DRIVER_JSON} could not be written ({exc})", file=sys.stderr)
            return 1
        print(f"{folder.name}: {phrase(written) or 'the owner'} (v{DRIVER_VERSION})")
        return 0
    name, why = read(folder)
    if why:
        print(f"{folder.name}: {why}")
        return 1
    print(f"{folder.name}: {phrase(name) or 'the owner'}")
    return 0


if __name__ == "__main__":
    import sys

    raise SystemExit(_main(sys.argv[1:]))
