"""Driver profiles on one PC: several drivers, their histories apart, one click to switch.

The app already knows whose drive a folder is: `core.driver` reads the name beside a drive
(`driver.json` in the drive folder, never inside `session.json`), and every comparison — the
all-time best (`laps.pb`), the ideal lap (`analysis.theory`), the progress table
(`analysis.series`), History's gaps and the automatic clean-up's pairing (`core.thinning`) — keeps
one driver's drives apart from another's. This module adds the driver's own list of people who use
the PC and the one active at a time, in a small file in the app's state root (`profiles.json`,
beside `overlay-settings.json` and `target-times.json`):

    {"v": 1, "enabled": true, "active": "Alice", "profiles": ["Alice", "Bob"]}

* **The owner is always a profile**, the drives with no name (`core.driver.OWNER`, the empty
  string): every drive recorded on this PC before profiles existed, and every imported drive whose
  file names nobody. A named profile is the drives whose `driver.json` carries that name.
* **Switching never rewrites a drive.** The active profile is a setting in the state root: pages
  ask `active_key()` which driver's drives to show. No `session.json`, lap file or `driver.json`
  in an existing drive is touched by switching, adding, removing or turning profiles off.
* **Recordings carry the active profile from the moment the drive folder is created**
  (`name_new_drive`, called by `ingest.recorder.Recorder`): the name is written once beside the new
  folder, before its first row. A drive recorded while the owner is active gets no file, as today.
  A drive already on disk is never named or renamed by this path.
* **Off is today's behaviour.** With `enabled` false — and with no file written at all, which is
  the default — pages show what they showed before profiles existed (History lists every drive and
  names a foreign one, Career counts the owner's, recordings carry no name, the profile bar is not
  drawn). The choice of active profile is kept while off so turning it back on returns to it.
* **A failure is a sentence, never the owner by accident.** A file that cannot be read, a profile
  name that cannot be used, or an active profile that is not in the list is reported by
  `read_with_problem` and shown on the page and the bar; a change refuses to overwrite a file that
  could not be read in full, so one profile is never saved over the others.
* **Existing named drives keep working.** A drive somebody shared with `driver.json` "Alice"
  belongs to the Alice profile, exactly as it belonged to Alice before profiles existed; with no
  profile list it stays out of the owner's numbers as it always did.

Nothing here reaches the network, reads a lap file or changes a stored record's shape.
"""

from __future__ import annotations

import contextlib
import html
import re
import unicodedata
from datetime import datetime
from pathlib import Path
from typing import Any, Mapping, Sequence

from core import driver as core_driver

#: The file the profile list and the active choice live in, inside the app's state root.
PROFILES_JSON = "profiles.json"

#: Bumped when the file's shape changes; a file of another version is not read as this one.
PROFILES_VERSION = 1

#: The owner's key: drives with no name (`core.driver.OWNER`), always available.
OWNER = core_driver.OWNER

#: What the owner profile is called on a page. A named profile prints its own name.
OWNER_LABEL = "Owner"

#: The settings a missing file means: profiles **off**, which is today's behaviour (every page
#: shows what it always showed, recordings carry no name, the profile bar is not drawn). Turning
#: profiles on and adding a name is one visit to `/profiles`.
DEFAULT_SETTINGS: dict[str, object] = {
    "v": PROFILES_VERSION, "enabled": False, "active": OWNER, "profiles": [],
}

#: The sentence a page prints when the file exists and cannot be read at all.
UNREADABLE = ("the driver profiles file could not be read, so the owner's drives are shown")


# ---------------------------------------------------------------------------------- the settings
def settings_path() -> Path:
    """`<the app's state root>/profiles.json` — beside the other small settings files."""
    from core import state

    return Path(state.state_root()) / PROFILES_JSON


def as_flag(value: Any, default: bool = True) -> bool:
    """A checkbox, a query string or a JSON value as a flag. Absent takes `default`."""
    if value is None:
        return default
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return bool(value)


def _same(name: str) -> str:
    """What two names have in common when a person reads them as one: `Alice` and `ALICE`."""
    return unicodedata.normalize("NFC", core_driver.clean(name)).casefold()


@contextlib.contextmanager
def _one_change(path: str | Path | None):
    """One change to the profile list at a time, over both windows: it is read, changed and written."""
    from core import state
    from ingest import lock as folder_lock

    folder = state.cache_directory("profiles") if path is None else Path(path).parent
    folder.mkdir(parents=True, exist_ok=True)
    held = folder_lock.wait_acquire(folder, 3.0)
    if not held.held and held.holder is not None:
        raise ValueError("the other Sim Coach window is changing the driver profiles; nothing was "
                         "changed, try again in a moment")
    try:
        yield                                    # a folder that cannot be locked refuses the write itself
    finally:
        if held.held:
            held.release()


def _name_problem(value: Any) -> str | None:
    """Why this profile name cannot be used, or None when it can — one sentence."""
    if not isinstance(value, str):
        return "a profile name must be text"
    cleaned = core_driver.clean(value)
    if not cleaned:
        return "a profile name cannot be empty"
    if cleaned.casefold() == OWNER_LABEL.casefold():
        return (f"the name {OWNER_LABEL} is used for this PC's own drives; choose another "
                "profile name")
    return core_driver.problem(cleaned)


def _strict_name(value: Any) -> str:
    """The cleaned name, or `ValueError` with the sentence — for a change that writes the file."""
    why = _name_problem(value)
    if why is not None:
        raise ValueError(f"{why}; nothing was changed")
    return unicodedata.normalize("NFC", core_driver.clean(value))


def parse_settings(payload: object) -> tuple[dict[str, object], str]:
    """`(clean settings, problem)` from a file's payload; the problem is a sentence or `""`.

    An entry that cannot be used is left out and counted in the problem rather than guessed at:
    the owner's drives are shown in a file that cannot be read, and the page says why.
    """
    if not isinstance(payload, Mapping):
        return dict(DEFAULT_SETTINGS), (
            "the driver profiles file does not hold a table of values, so the owner's drives are shown")
    if payload.get("v") != PROFILES_VERSION:
        return dict(DEFAULT_SETTINGS), (
            f"the driver profiles file is version {payload.get('v')!r}; this build reads version "
            f"{PROFILES_VERSION}, so the owner's drives are shown")
    problems: list[str] = []
    enabled = as_flag(payload.get("enabled"), True)
    raw = payload.get("profiles")
    if raw is None:
        raw = []
    names: list[str] = []
    dropped = 0
    if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes)):
        problems.append("the profile list could not be read")
        raw = []
    for item in raw:
        if not isinstance(item, str):
            dropped += 1
            continue
        name = core_driver.clean(item)
        if not name or core_driver.problem(name) is not None or name in names:
            dropped += 1
            continue
        names.append(name)
    if dropped:
        problems.append(f"{dropped} profile name{'s' if dropped != 1 else ''} could not be read")
    active_raw = payload.get("active", OWNER)
    if active_raw is None:
        active_raw = OWNER
    if not isinstance(active_raw, str):
        problems.append("the active profile could not be read, so the owner's drives are shown")
        active = OWNER
    else:
        active = core_driver.clean(active_raw)
        if active and active not in names:
            problems.append(
                f"the active profile {active!r} is not in the list, so the owner's drives are shown")
            active = OWNER
    return ({"v": PROFILES_VERSION, "enabled": enabled, "active": active, "profiles": names},
            "; ".join(problems))


def clean_settings(payload: object) -> dict[str, object]:
    """The settings a stored payload may state, with unusable entries left out."""
    return parse_settings(payload)[0]


def read_with_problem(path: str | Path | None = None) -> tuple[dict[str, object], str]:
    """`(settings, problem)`: the profile list and a sentence when the file could not be used.

    Never raises: every page asks this. A missing file is profiles on with only the owner and no
    problem. A file that exists and cannot be parsed, is another version, or holds entries this
    build cannot use is reported in `problem` so a page says so instead of pretending the list was
    never there.
    """
    target = Path(path) if path is not None else settings_path()
    from core.session import read_json

    try:
        # opens the file rather than stating it first (a page render makes no `Path.stat` call, the
        # speed budget's rule); waits out the instant another window is replacing it, and takes the
        # mark Notepad adds
        payload = read_json(target)
    except FileNotFoundError:
        return dict(DEFAULT_SETTINGS), ""
    except (OSError, ValueError, RecursionError):
        return dict(DEFAULT_SETTINGS), UNREADABLE
    return parse_settings(payload)


def read_settings(path: str | Path | None = None) -> dict[str, object]:
    """The driver profiles, or the defaults when there is no file or it cannot be read."""
    return read_with_problem(path)[0]


def for_change(path: str | Path | None = None) -> dict[str, object]:
    """The settings on disk, for a change to them; raises `ValueError` when not all could be read.

    A change is written as the whole file. With a file that could not be read in full, saving a
    profile would silently drop what was in it, so nothing is changed and the driver is told.
    """
    settings, problem = read_with_problem(path)
    if problem:
        raise ValueError(f"{problem}; nothing was changed. Close any program that has the driver "
                         "profiles file open and try again; if that does not help, the file is "
                         "damaged: rename or delete it in the app's folder")
    return settings


def _validate_for_write(payload: object) -> dict[str, object]:
    """The whole file as it will be written, refusing anything this build cannot keep."""
    if not isinstance(payload, Mapping):
        raise ValueError("the driver profiles settings must be a table of values")
    enabled = as_flag(payload.get("enabled"), True)
    raw = payload.get("profiles")
    if raw is None:
        raw = []
    if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes)):
        raise ValueError("the profile list must be a list of names; nothing was changed")
    names: list[str] = []
    for item in raw:
        name = _strict_name(item)
        if name in names:
            raise ValueError(f"the profile {name!r} is listed twice; nothing was changed")
        names.append(name)
    active_raw = payload.get("active", OWNER)
    if active_raw is None:
        active_raw = OWNER
    if not isinstance(active_raw, str):
        raise ValueError("the active profile must be a name or empty; nothing was changed")
    active = core_driver.clean(active_raw)
    if active and active not in names:
        raise ValueError(f"there is no profile called {active!r}; nothing was changed")
    return {"v": PROFILES_VERSION, "enabled": enabled, "active": active, "profiles": names}


def write_settings(payload: object, path: str | Path | None = None) -> dict[str, object]:
    """Save the profile list and answer what was saved. Raises `ValueError` on a bad entry.

    Written beside itself and renamed onto the name (`core.session.write_json_atomic`), so a read
    that lands while it is being written sees the old settings or the new ones and never half of
    each. An `OSError` that remains is raised: the route turns it into a sentence.
    """
    clean = _validate_for_write(payload)
    target = Path(path) if path is not None else settings_path()
    from core.session import write_json_atomic

    write_json_atomic(target, clean)
    return clean


# --------------------------------------------------------------------------------- the choices
def add(name: object, path: str | Path | None = None) -> dict[str, object]:
    """Add one named profile (the owner is always there); refuses a duplicate or bad name.

    Drives are matched by the name exactly as it is written beside them, so a second profile that
    differs only in capitals would split one person in two.
    """
    cleaned = _strict_name(name)
    if core_driver.is_owner_name(cleaned):
        raise ValueError(f"{cleaned} is your own name: drives with it are the {OWNER_LABEL}'s already; "
                         "nothing was changed")
    with _one_change(path):
        current = for_change(path)
        there = next((item for item in current["profiles"] if _same(str(item)) == _same(cleaned)), None)
        if there is not None:
            raise ValueError(f"a profile called {there!r} already exists; nothing was changed")
        current["profiles"] = [*list(current["profiles"]), cleaned]
        return write_settings(current, path)


def remove(name: object, path: str | Path | None = None) -> dict[str, object]:
    """Remove a name from the list; its drives and their name files are left untouched."""
    if not isinstance(name, str):
        raise ValueError("a profile name must be text; nothing was changed")
    cleaned = core_driver.clean(name)
    if not cleaned:
        raise ValueError("the owner is always a profile and cannot be removed; nothing was changed")
    with _one_change(path):
        current = for_change(path)
        if cleaned not in current["profiles"]:
            raise ValueError(f"there is no profile called {cleaned!r}; nothing was changed")
        current["profiles"] = [item for item in current["profiles"] if item != cleaned]
        if current["active"] == cleaned:
            current["active"] = OWNER
        return write_settings(current, path)


def switch(name: object, path: str | Path | None = None) -> dict[str, object]:
    """Make one profile active (`""` or None is the owner); refuses a name not in the list."""
    if name is None:
        key = OWNER
    elif isinstance(name, str):
        key = core_driver.clean(name)
    else:
        raise ValueError("a profile name must be text; nothing was changed")
    with _one_change(path):
        current = for_change(path)
        if key and key not in current["profiles"]:
            raise ValueError(f"there is no profile called {key!r}; nothing was changed")
        current["active"] = key
        return write_settings(current, path)


def set_enabled(flag: object, path: str | Path | None = None) -> dict[str, object]:
    """Turn profiles on or off; off is today's behaviour (the owner's drives, no new name files)."""
    with _one_change(path):
        current = for_change(path)
        current["enabled"] = as_flag(flag, True)
        return write_settings(current, path)


# --------------------------------------------------------------------------------- what pages ask
def enabled(path: str | Path | None = None) -> bool:
    """Are profiles on? A missing file is off: every page as today."""
    return bool(read_with_problem(path)[0]["enabled"])


def active_filter(path: str | Path | None = None) -> str | None:
    """The driver key pages should show, or None when profiles are off or unreadable (all today)."""
    settings, problem = read_with_problem(path)
    if problem or not settings["enabled"]:
        return None
    return str(settings["active"] or OWNER)


def clean_up_filter(path: str | Path | None = None) -> str | None:
    """Whose drives the clean-up may look at; None is every drive, as it is while profiles are off.

    Raises `ValueError` when the file is there and cannot be read: deleting must not go on as if
    nobody had profiles.
    """
    settings, problem = read_with_problem(path)
    if problem:
        raise ValueError(problem)
    return str(settings["active"] or OWNER) if settings["enabled"] else None


def active_key(path: str | Path | None = None) -> str:
    """The driver key of the active profile: `""` (owner) when off, unreadable, or the owner."""
    return active_filter(path) or OWNER


def label(key: str) -> str:
    """What a page prints for a profile key: `Owner` for the empty key, else the driver label."""
    text = str(key or "")
    if not text:
        return OWNER_LABEL
    return core_driver.label(text)


#: Why the newest drive carries no driver name although a profile is active; "" when it does. The
#: profile bar says it on every page.
naming_problem = ""


def _twin_name(folder: Path, source: str = "") -> str | None:
    """The name of the same drive in the other window's folder, "" for none; None without a twin.

    Both windows make a folder within seconds. The profile can be switched in between, and one drive
    would then belong to two people.
    """
    from core.session import read_json
    from ingest.lifecycle import MARKER
    from laps.pb import SAME_DRIVE_S

    shape = re.compile(r"(\d{4}-\d{2}-\d{2}_\d{4})_(.+?)(?:-\d+)?$")
    mine = shape.match(folder.name)
    if mine is None:
        return None
    at = datetime.strptime(mine[1], "%Y-%m-%d_%H%M")
    for other in folder.parent.iterdir():
        theirs = shape.match(other.name)
        if other.name == folder.name or theirs is None or theirs[2] != mine[2]:
            continue
        if abs((datetime.strptime(theirs[1], "%Y-%m-%d_%H%M") - at).total_seconds()) > SAME_DRIVE_S:
            continue
        if (other / MARKER).exists():
            try:
                theirs_source = str(read_json(other / "session.json").get("source") or "")
            except (OSError, ValueError, AttributeError):
                theirs_source = ""
            if source and theirs_source == source:
                continue                         # this window's own drive before, not the other window's
            key = core_driver.key(other)
            return None if core_driver.unreadable(key) else key
    return None


def name_new_drive(folder: str | Path, path: str | Path | None = None, *,
                   source: str = "") -> tuple[str, str]:
    """`_name_new_drive`, with its problem kept for the pages. `source` is what this window reads."""
    global naming_problem
    written, problem = _name_new_drive(folder, path, source)
    naming_problem = problem
    if problem:
        print(f"[Sim Coach] {problem}", flush=True)
    return written, problem


def _name_new_drive(folder: str | Path, path: str | Path | None = None,
                    source: str = "") -> tuple[str, str]:
    """Write the active named profile beside a drive folder that has just been created.

    Answers `(written name, problem sentence)`. Nothing is written for the owner, or while profiles
    are off; a folder that already holds a drive or a name file is refused, so this path can never
    rewrite an existing drive. Called once by `ingest.recorder.Recorder` when the folder is made.
    """
    folder = Path(folder)
    settings, problem = read_with_problem(path)
    if problem:
        return "", f"the driver profile name was not written: {problem}"
    if not settings["enabled"]:
        return "", ""
    key = str(settings["active"] or OWNER)
    try:
        twin = _twin_name(folder, source)
    except (OSError, ValueError):
        twin = None
    key = key if twin is None else twin
    if not key:
        return "", ""
    try:
        return core_driver.write_new(folder, key), ""
    except FileExistsError as exc:
        return "", f"the driver profile name was not written: {exc}"
    except (OSError, ValueError) as exc:
        return "", (f"the driver profile name could not be written beside the drive "
                    f"({type(exc).__name__}: {exc})")


def drive_counts(folders: Sequence[str | Path] | None = None, *,
                 sessions_dir: str | Path | None = None) -> dict[str, int]:
    """How many drive folders belong to each driver key (unreadable keys counted on their own).

    One listing of the sessions folder and one `core.driver.key` per folder, under the caller's
    `one_walk` when there is one.
    """
    from core.session import list_session_folders

    if folders is None:
        folders = list_session_folders(Path(sessions_dir) if sessions_dir is not None else None)
    out: dict[str, int] = {}
    for folder in folders:
        key = core_driver.key(folder)
        out[key] = out.get(key, 0) + 1
    return out


# ------------------------------------------------------------------------------------- the page
def _esc(value: object) -> str:
    return html.escape(str(value), quote=True)


def safe_next(value: object) -> str:
    """A same-app path to come back to after a switch, else `/` (never another host)."""
    text = str(value or "").strip()
    if (not text.startswith("/") or text.startswith("//")
            or any(char in text for char in "\r\n\t")):
        return "/"
    return text


def bar(next_path: str = "/") -> str:
    """The one-click profile switch drawn under the title on every page; `""` when profiles are off.

    Plain forms posting to `/profiles/switch`, so it works with scripts switched off: one click on
    a profile's button makes it the active one and returns to the page the driver was on. The
    current profile is a word ("current") as well as a style, so nothing is explained by colour
    alone. Each button carries the profile's name as its accessible name.
    """
    settings, problem = read_with_problem()
    if not settings["enabled"] and not problem:
        return ""
    active = str(settings["active"] or OWNER) if settings["enabled"] else ""
    # A file that could not be read is said on every page even while profiles are off: a failure
    # must never look like "profiles were never set up".
    settings = {**settings, "profiles": settings["profiles"] if settings["enabled"] else []}
    back = safe_next(next_path)
    parts = ['<div class="profilebar" role="group" aria-label="Driver profile">',
             '<span class="muted">Profile</span>']

    def one(key: str, text: str) -> str:
        if key == active:
            return (f'<span class="profilecurrent" aria-current="true">{_esc(text)} '
                    '(current)</span>')
        return ('<form method="post" action="/profiles/switch" class="profileform">'
                f'<input type="hidden" name="next" value="{_esc(back)}">'
                f'<button type="submit" name="name" value="{_esc(key)}" '
                f'aria-label="Switch to {_esc(text)}" title="show the drives of {_esc(text)}">'
                f'{_esc(text)}</button></form>')

    parts.append(one(OWNER, OWNER_LABEL))
    for name in settings["profiles"]:
        parts.append(one(str(name), str(name)))
    if problem:
        parts.append(f'<span class="profileproblem" role="alert">{_esc(problem)}</span>')
    if naming_problem:
        parts.append('<span class="profileproblem" role="alert">The newest drive counts as the owner\'s: '
                     f'{_esc(naming_problem)}. You can name it in History.</span>')
    parts.append('<a class="profilemanage" href="/profiles">Add or manage profiles</a>')
    parts.append("</div>")
    return "".join(parts)


def page_body(settings: Mapping[str, object], problem: str, counts: Mapping[str, int],
              *, error: str = "", message: str = "") -> str:
    """The `/profiles` page: who drives here, which one is active, and the switches.

    Plain forms only; every control has a visible label and an accessible name; the current
    profile is named in words; the three colour modes come from the page frame's variables.
    """
    active = str(settings.get("active") or OWNER)
    enabled_now = bool(settings.get("enabled", True))
    names = [str(name) for name in (settings.get("profiles") or [])]
    parts = ["<div class='profilespage'>", "<h2>Driver profiles</h2>",
             "<p class='muted lede'>Each person who drives on this PC has their own History, "
             "Career page, best laps, ideal lap, progress and automatic clean-up. Switching "
             "profiles changes which drives the pages show. It never rewrites a drive folder or "
             "a stored record. A drive recorded while a named profile is active gets that name "
             "written beside it the moment the drive folder is created; a drive already on disk "
             "is left as it is.</p>"]
    for sentence in (problem, error):
        if sentence:
            parts.append(f'<p class="profileproblem" role="alert">{_esc(sentence)}</p>')
    if message:
        parts.append(f'<p class="muted" role="status">{_esc(message)}</p>')
    state_word = "on" if enabled_now else "off"
    parts.append(
        f'<p class="muted">Profiles are <b>{state_word}</b>. '
        + ("Every page shows the active profile's drives and new recordings carry the active "
           "profile's name." if enabled_now else
           "Every page shows the owner's drives and new recordings carry no name, as before "
           "profiles existed.")
        + "</p>")
    action = "disable" if enabled_now else "enable"
    label_text = "Turn profiles off" if enabled_now else "Turn profiles on"
    parts.append('<form method="post" action="/profiles/settings" class="profileform">'
                 f'<button type="submit" name="action" value="{action}" '
                 f'aria-label="{label_text}">{label_text}</button></form>')

    mine, unread = core_driver.owner_name_with_problem()
    if unread:
        parts.append(f'<p class="profileproblem" role="alert">{_esc(unread)}</p>')
    parts.append("<h3>Your own name</h3>"
                 '<form method="post" action="/profiles/settings" class="profileowner">'
                 '<p><label for="ownername">My name is</label> '
                 f'<input id="ownername" name="name" type="text" maxlength="60" autocomplete="off" '
                 f'value="{_esc(mine)}"> '
                 '<button type="submit" name="action" value="owner">Save my name</button></p>'
                 '<p class="muted">A drive with this name on it counts as your own, like a drive without '
                 'a name. Empty: only drives without a name are yours.</p></form>')

    parts.append("<h3>Whose drives the pages show</h3><table><tr><th>profile</th>"
                 "<th>drives</th><th>switch</th><th></th></tr>")
    rows: list[tuple[str, str]] = [(OWNER, OWNER_LABEL)] + [(name, name) for name in names]
    for key, text in rows:
        count = int(counts.get(key, 0))
        if key == active:
            switch_cell = '<span class="profilecurrent" aria-current="true">current</span>'
        else:
            switch_cell = (
                '<form method="post" action="/profiles/switch" class="profileform">'
                '<input type="hidden" name="next" value="/profiles">'
                f'<input type="hidden" name="name" value="{_esc(key)}">'
                f'<button type="submit" aria-label="Switch to {_esc(text)}">Switch</button>'
                '</form>')
        remove_cell = ""
        if key != OWNER:
            remove_cell = (
                '<form method="post" action="/profiles/settings" class="profileform">'
                f'<input type="hidden" name="name" value="{_esc(key)}">'
                '<button type="submit" name="action" value="remove" '
                f'aria-label="Remove {_esc(text)} from the list">Remove from list</button>'
                '</form>')
        what = "drives with no name" if key == OWNER else "drives named " + text
        parts.append(f'<tr><td>{_esc(text)}</td><td>{count} '
                     f'<span class="muted">({_esc(what)})</span></td>'
                     f'<td>{switch_cell}</td><td>{remove_cell}</td></tr>')
    parts.append("</table>")
    others = sorted((key, count) for key, count in counts.items()
                    if key and key not in names and not core_driver.unreadable(key))
    if others:
        parts.append("<h3>Other names on this PC</h3><p class='muted'>These drives belong to nobody in "
                     "the list, so no profile's History shows them.</p><ul>")
        for key, count in others:
            parts.append(f'<li>{_esc(key)}: {count} drive{"s" if count != 1 else ""} '
                         '<form method="post" action="/profiles/settings" class="profileform">'
                         f'<input type="hidden" name="name" value="{_esc(key)}">'
                         '<button type="submit" name="action" value="add" '
                         f'aria-label="Add {_esc(key)} as a profile">Add as a profile</button></form></li>')
        parts.append("</ul>")
    broken = sum(count for key, count in counts.items() if core_driver.unreadable(key))
    if broken:
        parts.append(f'<p class="muted note">{broken} drive'
                     f'{"s have" if broken != 1 else " has"} a name file that cannot be read, so '
                     f'{"they are" if broken != 1 else "it is"} in no profile\'s history.</p>')

    parts.append("<h3>Add a profile</h3>"
                 '<form method="post" action="/profiles/settings" class="profileadd">'
                 '<p><label for="profilename">Profile name</label> '
                 '<input id="profilename" name="name" type="text" maxlength="60" '
                 'autocomplete="off" required> '
                 '<button type="submit" name="action" value="add">Add profile</button></p>'
                 '<p class="muted">A drive that already carries a name (for example one somebody '
                 'shared) appears under the profile with that name. Removing a profile from this '
                 'list leaves its drives and their name files untouched; add the same name back '
                 'to see them again.</p></form>')
    parts.append("<p class='muted'><a href='/'>← this run</a> · <a href='/history'>History</a> · "
                 "<a href='/career'>Career</a> · <a href='/backup'>Back up and restore</a></p>")
    parts.append("</div>")
    return "".join(parts)
