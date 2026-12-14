"""The answers a finished session folder gives that cost a read, kept so a restart pays once.

G15 (2026-11-30 rig check §2): `/` and `/history` ask `core.session.summary()` for every folder on
disk, and on a folder nothing has read yet that answer needs `laps.read.classify_folder(lean=True)`
— 0.9 s to 10.6 s per folder on the rig, 45.7 s for the 17 sessions there. L12 made the *second*
load free by keeping the verdict in memory; the first load after start-up still re-read all 661 MB,
and `start.bat` opens the browser on exactly that page.

A finished folder does not change, so its answer is written here and read back on the next run:

* **keyed by the folder's identity**, the same rule L12 caches on — the path and the size and mtime
  of `session.json` and `raw.csv.gz`. A delete, a lap delete or a new lap changes one of those, so a
  stale record can never answer for a folder that has moved on (§13 D1: an unknown is never turned
  into an answer);
* **keyed by the reader's own source**, so a build that changes the classification rules — or the
  driver's install of a new version over the old one — cannot answer from an old record;
* **written outside the session folder**, in `<project root>/.cache/verdicts/`, so an export (which
  zips every file of a session folder), a `robocopy` of `sessions/`, or a read-only drive never
  carries it, and deleting the cache costs nothing but one slow page;
* **never fatal**: a cache that cannot be written is not a page that fails — the answer is already
  in hand, and the next start-up simply reads the folder again. This is the same rule
  `write_json_atomic` follows for a locked `session.json`.

A record holds no telemetry rows: the per-lap answers History prints and the best-lap choice, about
1 kB per session.
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
from pathlib import Path
from typing import Any, Iterable

from core import state

#: Bumped when the *shape* of a record changes. What it *means* is `RULES`.
VERSION = 1

#: **The rule generation of a folder's reader answer** (v0.3.32). Bumped by hand, only when what
#: the reader says about a folder changes — the lap type, the validity and its reason, the best lap,
#: the merged record rows.
#:
#: Until v0.3.31 this store keyed on the **digest** of `RULE_FILES`'s bytes. That was already
#: install-proof — the rig's 2026-12-26 measurement was why it was changed from sizes and mtimes — but
#: a digest still expires 96 stored answers because a *comment* moved, and it is not the rule the
#: release's finding asks for: *a stored answer for a given version stays valid*. A number is that
#: statement, and `tests/test_facts_version.py` is what keeps it honest: it compares a checked-in
#: set of reader answers with a fresh computation and fails, naming the value and the version, when one
#: moved and `RULES` did not.
RULES = 1

#: The files whose content decided a v0.3.31 record — named for the migration only. A record written
#: by that build carries `[VERSION, [[name, size, digest], ...]]`, and it is **adopted** by this build
#: when it names exactly these files: the install that introduces versions must not throw away the
#: answers it exists to preserve (`_legacy_fingerprint`).
RULE_FILES = ("laps/read.py", "laps/classify.py", "laps/authority.py", "core/session.py")

#: Set by a test (or a build that keeps its cache elsewhere). `None` = `<project root>/.cache`.
_DIRECTORY: Path | None = None

_MEMORY: dict[tuple[Any, ...], dict[str, Any]] = {}
_LOCK = threading.Lock()
_FINGERPRINT: list[Any] | None = None


def project_root() -> Path:
    """The folder `core` lives in — repeated here so this module imports nothing project-internal."""
    return Path(__file__).resolve().parent.parent


def directory() -> Path:
    """Where the records live. The driver never needs to see this folder.

    `core.state` decides the root, not this module's own `project_root()`: the rig's test run wrote
    603 records into the install's verdict store (2026-12-07, step 9), and a store a test wrote is
    a store the driver's next page would answer from.
    """
    return Path(_DIRECTORY) if _DIRECTORY is not None else state.cache_directory("verdicts")


def set_directory(path: Path | None) -> None:
    """Point the cache somewhere else (tests) and forget what was in memory."""
    global _DIRECTORY
    _DIRECTORY = None if path is None else Path(path)
    forget()


def fingerprint() -> int:
    """What a record must be able to say it was made by: this build's **reader rule generation**.

    v0.3.26–v0.3.31 stored the sha256 of `RULE_FILES`' bytes here, which is not a file date and does
    survive an install with unchanged bytes (the rig's 2026-12-05 measurement: 55.2 s of the first
    page after an install was 62 stored answers expired by mtime — v0.3.26 stopped that). A digest is
    still not a *version*: it expires every answer when a comment, a page string or an unrelated
    function in `core/session.py` changes. `RULES` is the number that changes only when the answer
    does, and `tests/test_facts_version.py` fails a change that forgot to bump it.
    """
    return RULES


def _legacy_fingerprint(value: Any) -> bool:
    """Is `value` a v0.3.26–v0.3.31 fingerprint of exactly these rule files, for this shape?

    `[VERSION, [[name, size, digest], ...]]`. Adopting it is what makes this install the first that
    throws no stored answer away; a record naming other files, or another shape, is not adopted.
    """
    if not isinstance(value, (list, tuple)) or len(value) != 2 or value[0] != VERSION:
        return False
    sources = value[1]
    if not isinstance(sources, (list, tuple)):
        return False
    try:
        return [str(row[0]) for row in sources] == list(RULE_FILES)
    except (TypeError, IndexError, KeyError):
        return False


def _code_matches(value: Any) -> bool:
    return value == fingerprint() or _legacy_fingerprint(value)


def _plain(value: Any) -> Any:
    """A key as JSON writes it: tuples become lists, and nothing else changes."""
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    return value


def _record_path(folder: Path) -> Path:
    name = hashlib.sha1(str(Path(folder)).encode("utf-8")).hexdigest()[:20]
    return directory() / f"{name}.json"


def get(folder: Path, key: tuple[Any, ...] | None, *, allow_stale: bool = False) -> dict[str, Any] | None:
    """The stored answer for `folder` if `key` (its identity) is the one the record was made for.

    `allow_stale=True` answers with a record of another rule version too (v0.3.32): the folder's
    identity still matches, so it is this folder's answer, made by the previous rules. A page shows
    it and marks the row being updated. It is **not** put in the in-memory cache: a stale answer must
    not outlive the record the sweep is about to replace.
    """
    return get_state(folder, key, allow_stale=allow_stale).get("answer")


def get_state(folder: Path, key: tuple[Any, ...] | None, *,
              allow_stale: bool = False) -> dict[str, Any]:
    """`get` plus whether the answer is this build's: `{"answer", "fresh", "stored"}`."""
    empty: dict[str, Any] = {"answer": None, "fresh": False, "stored": False}
    if key is None:
        return empty
    with _LOCK:
        hit = _MEMORY.get(tuple(key))
    if hit is not None:
        return {"answer": hit, "fresh": True, "stored": True}
    try:
        record = json.loads(_record_path(folder).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return empty
    if record.get("v") != VERSION or record.get("key") != _plain(key):
        return empty
    answer = record.get("answer")
    if not isinstance(answer, dict) or "lap_details" not in answer:
        return empty
    fresh = _code_matches(record.get("fingerprint"))
    if not fresh and not allow_stale:
        return {"answer": None, "fresh": False, "stored": True}
    if fresh:
        with _LOCK:
            _MEMORY[tuple(key)] = answer
    return {"answer": answer, "fresh": fresh, "stored": True}


def put(folder: Path, key: tuple[Any, ...] | None, answer: dict[str, Any]) -> None:
    """Keep `answer` for `folder` — in memory, and on disk for the next start-up."""
    if key is None:
        return
    with _LOCK:
        _MEMORY[tuple(key)] = answer
    path = _record_path(folder)
    record = {"v": VERSION, "fingerprint": fingerprint(), "folder": str(Path(folder)),
              "key": _plain(key), "answer": answer}
    tmp = path.with_suffix(f".{os.getpid()}-{threading.get_ident()}.tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tmp.open("w", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(record, separators=(",", ":")))
        os.replace(tmp, path)
    except OSError:                        # a locked or read-only cache folder is not an error here
        try:
            tmp.unlink()
        except OSError:
            pass


def forget_one(folder: Path) -> None:
    """Drop one folder's record — its session was just deleted, or its laps were."""
    get_path = _record_path(folder)
    with _LOCK:
        for key in [key for key in _MEMORY if str(Path(folder)) == key[0]]:
            _MEMORY.pop(key, None)
    try:
        get_path.unlink()
    except OSError:
        pass


def forget() -> None:
    """Forget the whole in-memory store (a restart's worth of forgetting, without the process)."""
    with _LOCK:
        _MEMORY.clear()


def clear() -> None:
    """Delete every record — what a test wants, and what a `--clear-cache` switch would do."""
    forget()
    try:
        for path in directory().glob("*.json"):
            path.unlink()
    except OSError:
        pass


def prune(present: Iterable[Path]) -> int:
    """Delete records for folders that are no longer on disk. Returns how many went.

    Called by the start-up sweep. A record is keyed by a hash of the folder path, so a session the
    driver deleted leaves a file nothing will ever ask for again — small, but this is a cache in the
    driver's install directory and it should not grow without bound.
    """
    keep = {str(Path(folder)) for folder in present}
    dropped = 0
    try:
        paths = list(directory().glob("*.json"))
    except OSError:
        return 0
    for path in paths:
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            record = {}
        if str(record.get("folder")) in keep:
            continue
        try:
            path.unlink()
            dropped += 1
        except OSError:
            pass
    return dropped
