"""The problem report the driver reads and decides to send.

Sim Coach keeps enough state on this PC to answer "what is this build doing and what
went wrong": the versions, the size of the sessions pool, the recorder's live state, the
start-up sweep's report, the overlay feed, the newest backup and the logs the app writes
beside its drives. When something looks wrong, the driver (or whoever helps them) needs
that state in one place. This module builds one plain-text report from it, shows it on
the Diagnostics page first, and writes it as one file only when the driver presses
**Save report**. Nothing is sent anywhere: the app has no upload, no account and no
server beyond this PC, and the report is a file the driver chooses what to do with.

**What is in the report, and why**

* **Versions** — the app, contract, lap-file and stored-answer versions, Python, the
  operating system and the four runtime packages: which build and environment wrote
  the rest.
* **Pool** — the number of drives, drive folders, counted laps and folders that could
  not be read, all from the app's own folder helpers and stored answers
  (`core.session.one_walk`, `laps.pb.qualifying`, `laps.history._fold`). The size says
  whether a page is slow on ten drives or on a thousand.
* **Recorder** — the same state line the page shows (`core.serve.service_state`), its
  message and its last error.
* **Start-up sweep** — `core.warm.priority_state`/`redo_state`: whether the background
  pass is running, at what priority, how far through a redo it is, and how long pages
  took recently (`core.warm.read_page_log`).
* **Overlay** — the overlay feed's settings and health (`core.overlay_feed`).
* **Backup and clean-up** — the newest file in the backups folder and the last run in
  the clean-up log (`core.thinning.read_log`).
* **Second screen** — whether the tablet listener is running, on which port and scheme;
  the pairing token, the certificate and every address that carries the token are left
  out on purpose.
* **Recent errors** — only the error lines those parts of the app already keep; the
  console window is not saved to a file by the app, and the report says so instead of
  pretending to have a log.

**What is never in the report**

Tokens and pairing addresses, certificates and keys, folder and file paths, and user
names. Every dynamic value (an error message, a state sentence, a log line) is cleaned
before it is put in, and the finished text is checked again: a path, a file name, a
long token-like string, a certificate header or a known user name is replaced with
`[left out]` and counted in the report's own "Redacted" line. The fixed text of the
report names no path and no file name either.

**Saving**

`save_report` checks the text the driver previewed and writes it atomically to
`<state root>/problem-reports/sim-coach-problem-report.txt`. The page posts the preview
text itself, so what is saved is exactly what the driver read; a failed check writes
nothing and says why in words.
"""

from __future__ import annotations

import getpass
import html
import importlib.metadata
import os
import platform
import re
import struct
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Mapping

#: The folder under the state root the saved report goes to, and the one file's name.
#: One fixed name on purpose: pressing **Save report** twice replaces the one file
#: instead of filling a folder with copies the driver has to choose between.
REPORTS_DIR = "problem-reports"
REPORT_NAME = "sim-coach-problem-report.txt"
#: The header every report starts with; `save_report` refuses text that is not one.
REPORT_TITLE = "Sim Coach problem report"
#: The most text the save route will write (the report is a few kilobytes; a limit is a
#: guard, not a target).
MAX_CHARS = 200_000

#: The packages `requirements.txt` installs for the app itself. Their versions are part
#: of the environment a report describes; a package that is not installed is named as
#: missing rather than left out silently.
RUNTIME_PACKAGES = ("fastapi", "uvicorn", "pandas", "numpy")

#: What a cleaned value is replaced with, and the marker the final check looks for.
LEFT_OUT = "[left out]"
#: A known name while the patterns run: one word, so that a path with it in is found whole.
NAME_MARK = "\u0001"
#: The most of one value that is looked at; what is kept of it is a short line.
MAX_DETAIL = 4000

#: What a dynamic string may not carry. Kept here (not in the page code) so the tests
#: and the report use one rule.
_PEM_BLOCK = re.compile(r"-----\s*BEGIN[^-]*-----.*?-----\s*END[^-]*-----", re.S)
_PEM_MARK = re.compile(r"-----\s*(?:BEGIN|END)\s+[A-Z ]+-----")
# a space belongs to the path when another separator still follows: `C:\\Users\\Jo Smith\\x`
_WINDOWS_PATH = re.compile(
    r"(?<![A-Za-z0-9])[A-Za-z]:[\\/](?:[^\s\"'<>|]|[ ](?=[^\"'<>|:\r\n]*[\\/]))*")
_UNC_PATH = re.compile(r"\\\\(?:[^\s\"'<>|]|[ ](?=[^\"'<>|:\r\n]*[\\/]))+")
_POSIX_PATH = re.compile(r"(?<![\w.])/(?:[^\s/\"'<>|]+)(?:/[^\s/\"'<>|]*)*")
_FILE_NAME = re.compile(
    r"\b[\w.-]+\.(?:csv|json|jsonl|colz|scb|scbackup|zip|log|txt|md|ini|bat|dll|exe|py"
    r"|pem|crt|cer|key|mobileconfig|lean)\b", re.I)
_EXCEPTION_NAME = re.compile(
    r"\b(?:EmptyLap|StreamDamageError|[A-Z][A-Za-z0-9_]*(?:Error|Exception|Refused))\b")
_TOKENISH = re.compile(r"(?<![A-Za-z0-9_-])[A-Za-z0-9_-]{24,}(?![A-Za-z0-9_-])")
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

#: The words the report's own fixed text uses (a user name equal to one of them is not a
#: leak when it appears there; dynamic values are still cleaned). Expanded from a report
#: built on an empty state, plus the names an operating system line may print.
_FIXED_WORDS = frozenset({
    'a', 'above', 'addresses', 'allowed', 'already', 'and', 'another', 'answered', 'answers', 'anything',
    'anywhere', 'app', 'are', 'attached', 'automatic', 'background', 'backup', 'backups', 'belong', 'best',
    'bests', 'bit', 'build', 'built', 'by', 'certificate', 'certificates', 'change', 'chosen', 'clean',
    'coach', 'confirmed', 'connected', 'console', 'contract', 'could', 'counted', 'cpu', 'decide', 'does',
    'doing', 'drive', 'driver', 'drivers', 'drives', 'environment', 'error', 'errors', 'facts', 'fastapi',
    'feed', 'few', 'file', 'files', 'finished', 'first', 'folder', 'folders', 'formats', 'frames',
    'from', 'game', 'generic', 'health', 'holds', 'how', 'if', 'in', 'invalid', 'is',
    'it', 'its', 'keep', 'keeps', 'kept', 'key', 'keys', 'lap', 'laps', 'last',
    'left', 'like', 'lines', 'link', 'linux', 'listener', 'local', 'log', 'made', 'many',
    'match', 'much', 'named', 'names', 'needed', 'newest', 'no', 'none', 'not', 'note',
    'nothing', 'now', 'numpy', 'of', 'off', 'on', 'one', 'only', 'operating', 'or',
    'os', 'other', 'out', 'over', 'overlay', 'own', 'packages', 'page', 'pages', 'pairing',
    'pandas', 'parts', 'pass', 'paths', 'paused', 'pc', 'per', 'pool', 'priority', 'problem',
    'purpose', 'python', 'rate', 'read', 'recent', 'recorded', 'recorder', 'recording', 'reference', 'remove',
    'report', 'reported', 'right', 'rules', 'run', 'running', 'runs', 's', 'sample', 'save',
    'saved', 'screen', 'second', 'secrets', 'send', 'sends', 'sessions', 'sim', 'slow', 'source',
    'start', 'started', 'state', 'stay', 'stored', 'sweep', 'system', 'tablet', 'text', 'that',
    'the', 'them', 'this', 'those', 'thread', 'time', 'timed', 'timings', 'to', 'token',
    'tokens', 'unreadable', 'up', 'updating', 'user', 'uvicorn', 'valid', 'values', 'verdict', 'versions',
    'waits', 'what', 'whether', 'while', 'whole', 'why', 'window', 'worked', 'written', 'wrote',
    'x', 'yet', 'you', 'your', 'windows', 'amd64', 'arm64', 'darwin', 'macos', 'win32',
})


class ReportRefused(RuntimeError):
    """The text is not a report this app made, or carries something it must not."""


# ------------------------------------------------------------------------------- cleaning
def _user_names() -> list[str]:
    """The names this PC's account goes by, for the redactor — never printed.

    A real Windows login can be a full name or a short handle; the environment and
    `getpass` are asked, and the home folder's own name as a fallback. Short values
    and words the fixed report text uses are left out of the final check (a user
    named "sim" would otherwise redact "Sim Coach"), but are still cleaned from
    dynamic values when they are long enough to be a name.
    """
    found: list[str] = []
    for value in (os.environ.get("USERNAME"), os.environ.get("USER"), os.environ.get("LOGNAME")):
        if value:
            found.append(str(value).strip())
    try:
        found.append(str(getpass.getuser() or "").strip())
    except Exception:
        pass
    try:
        found.append(Path.home().name.strip())
    except Exception:
        pass
    out: list[str] = []
    for name in found:
        if len(name) >= 2 and name.lower() not in {item.lower() for item in out}:
            out.append(name)
    return out


def _known_secrets(state_root: str | Path | None = None) -> list[str]:
    """The literal secrets the redactor must never let through: user names and the
    second screen's token when it is on disk.

    The token file is only read here so that an error sentence that happened to quote
    it is cleaned before the report is built. Its contents never enter the report.
    """
    secrets = list(_user_names())
    candidates: list[Path] = []
    if state_root is not None:
        candidates.append(Path(state_root) / ".cache" / "second_screen" / "token")
    try:
        from core import second_screen

        candidates.append(second_screen.token_path())
    except Exception:
        pass
    for path in candidates:
        try:
            text = Path(path).read_text(encoding="utf-8").strip()
        except (OSError, ValueError):
            continue
        if len(text) >= 8 and text not in secrets:
            secrets.append(text)
    return secrets


def _replace_literal(text: str, needle: str, replacement: str = LEFT_OUT) -> tuple[str, int]:
    """Replace every whole-word occurrence of `needle` (case-insensitive), counting them."""
    if not needle:
        return text, 0
    pattern = re.compile(r"(?<![A-Za-z0-9_])" + re.escape(needle) + r"(?![A-Za-z0-9_])", re.I)
    return pattern.subn(replacement, text)


def clean_detail(value: Any, secrets: list[str] | tuple[str, ...] = ()) -> tuple[str, int]:
    """One dynamic value as it may appear in the report, and how many things it lost.

    This is the allow-by-shape half of the privacy rule: any sentence the app kept
    (an error, a note, a log line) is reduced to one line without paths, file names,
    exception class names, certificate blocks, token-like strings or known user names.
    The fixed report text is written by this module and never passes through here.
    """
    # one line of a few hundred characters is kept in the end: never search a whole log for it
    text = "" if value is None else str(value)[:MAX_DETAIL]
    text = _CONTROL.sub(" ", text)
    text = " ".join(text.split())
    if not text:
        return "", 0
    lost = 0
    text, count = _PEM_BLOCK.subn(LEFT_OUT, text)
    lost += count
    text, count = _PEM_MARK.subn(LEFT_OUT, text)
    lost += count
    # A name with a space in it ends a path for the pattern below, and its second half
    # would stay: such a name is first made one word, which then goes with its path.
    for secret in secrets:
        if len(str(secret)) >= 2:
            text, count = _replace_literal(text, str(secret), NAME_MARK)
            lost += count
    for pattern in (_WINDOWS_PATH, _UNC_PATH, _POSIX_PATH, _FILE_NAME):
        text, count = pattern.subn(LEFT_OUT, text)
        lost += count
    text, count = _EXCEPTION_NAME.subn("", text)
    lost += count
    text, count = _TOKENISH.subn(LEFT_OUT, text)
    lost += count
    text = text.replace(NAME_MARK, LEFT_OUT)
    text = " ".join(text.split()).lstrip(" :;,-")
    text = re.sub(r"\s*:\s*:", ":", text)
    if len(text) > 240:
        text = text[:237].rstrip() + "…"
    return text, lost


def forbidden_findings(text: str, secrets: list[str] | tuple[str, ...] = ()) -> list[str]:
    """Everything in `text` that must never be in a report, by kind.

    The check mirrors `tests/page_paths.py` (a page and its report carry no path, file
    name or exception class) and adds certificates, token-like strings and user names.
    It returns an empty list for a clean report, which is what the tests and the save
    route assert.
    """
    found: list[str] = []
    if _PEM_BLOCK.search(text) or _PEM_MARK.search(text) or "BEGIN CERTIFICATE" in text \
            or "PRIVATE KEY" in text:
        found.append("certificate")
    if _WINDOWS_PATH.search(text) or re.search(r"[A-Za-z]:[\\/]", text):
        found.append("drive letter")
    if "\\" in text:
        found.append("backslash")
    if _UNC_PATH.search(text):
        found.append("unc path")
    if _POSIX_PATH.search(text):
        found.append("absolute path")
    names = _FILE_NAME.findall(text)
    if names:
        found.append("file name")
    exceptions = _EXCEPTION_NAME.findall(text)
    if exceptions:
        found.append("exception")
    tokens = _TOKENISH.findall(text)
    if tokens:
        found.append("token-like text")
    for secret in secrets:
        name = str(secret)
        if len(name) < 3 or name.lower() in _FIXED_WORDS:
            continue
        pattern = re.compile(r"(?<![A-Za-z0-9_])" + re.escape(name) + r"(?![A-Za-z0-9_])", re.I)
        if pattern.search(text):
            found.append("user name")
            break
    return found


def _clean(value: Any, secrets: list[str], lost: list[int]) -> str:
    """`clean_detail` for the report builder: feeds the running redaction count."""
    text, count = clean_detail(value, secrets)
    lost[0] += count
    return text


# ------------------------------------------------------------------------------- versions
def _versions_lines(app_version: str | None) -> list[str]:
    from core import contract
    from laps import facts

    lines = ["VERSIONS (which build and environment wrote this report)"]
    lines.append(f"  Sim Coach {app_version or 'not reported'}")
    lines.append(f"  Contract {contract.CONTRACT_VERSION}")
    lines.append(f"  Lap files {contract.FORMAT_VERSION}")
    lines.append(
        f"  Stored answers facts {facts.FACTS_VERSION}, rules {facts.RULES_VERSION}, "
        f"verdict {facts.VERDICT_VERSION}, drive {facts.DRIVE_VERSION}, "
        f"drive rules {facts.DRIVE_RULES}")
    bits = 64 if struct.calcsize("P") == 8 else 32
    lines.append(f"  Python {platform.python_version()}, {bits}-bit")
    system = " ".join(part for part in (platform.system(), platform.release()) if part)
    machine = platform.machine()
    lines.append("  Operating system " + (f"{system} ({machine})" if machine else system))
    packages: list[str] = []
    for name in RUNTIME_PACKAGES:
        try:
            packages.append(f"{name} {importlib.metadata.version(name)}")
        except Exception:
            packages.append(f"{name} not installed")
    lines.append("  Packages " + ", ".join(packages))
    return lines


# ----------------------------------------------------------------------------------- pool
class _AnswerBook:
    """The least a fold asks of a corpus: the folders and their answers (`laps.history._fold`)."""

    def __init__(self, folders: list[Path], answers: dict[str, dict[str, Any] | None]) -> None:
        self.folders = list(folders)
        self._answers = answers

    def answer(self, folder: Path) -> dict[str, Any] | None:
        return self._answers.get(str(folder))


def _other_folder_counts(sessions_dir: Path, listed: set[Path]) -> tuple[int, int, int]:
    """Folders under `sessions_dir` that `list_session_folders` does not list, by why.

    Returns `(empty, unreadable, without_record)`. A folder the app does not call a
    drive is either an empty session (no rows yet) or a record that cannot be read; a
    folder with no session record is something else that happens to sit there. None
    is named, and no exception text is kept.
    """
    from core.session import read_json

    empty = unreadable = without_record = 0
    try:
        children = [path for path in Path(sessions_dir).iterdir() if path.is_dir()]
    except OSError:
        return 0, 0, 0
    for folder in children:
        if folder in listed:
            continue
        record = folder / "session.json"
        try:
            record.stat()
        except FileNotFoundError:
            without_record += 1
            continue
        except OSError:
            unreadable += 1
            continue
        try:
            payload = read_json(record)
            if not isinstance(payload, dict):
                unreadable += 1
            else:
                empty += 1
        except (OSError, ValueError, TypeError):
            unreadable += 1
    return empty, unreadable, without_record


def _light_answer(folder: Path, core_driver: Any) -> dict[str, Any]:
    """One folder's answer for the pool count, without reading a lap file.

    `session.json` supplies the identity, source and recorded lap list via
    `core.session._summary_from_claims`; when the start-up sweep has already stored the
    reader's answer, its lap rows replace the claims. Nothing is written and no lap is
    opened, so the Diagnostics page is fast on a pool of any size and leaves the cache
    to the sweep.
    """
    from core.session import _summary_from_claims, stored_answer

    answer = _summary_from_claims(folder)
    stored = stored_answer(folder)
    from_reader = False
    if isinstance(stored, dict) and stored:
        for key in ("lap_details", "best_lap_s", "best_lap", "best_by_condition",
                    "lap_source", "best_source"):
            if key in stored:
                answer[key] = stored[key]
        from_reader = True
    answer["from_reader"] = from_reader
    answer["driver"] = core_driver.key(folder)
    return answer


def _pool_lines(sessions_dir: Path, secrets: list[str], lost: list[int],
                errors: list[tuple[str, str]]) -> list[str]:
    from core import career, driver as core_driver
    from core.session import list_session_folders, one_walk
    from laps import history as history_mod
    from laps import pb

    lines = ["POOL (the sessions folder: how much there is to read)"]
    try:
        with one_walk():
            folders = list_session_folders(sessions_dir)
            answers: dict[str, dict[str, Any] | None] = {}
            stored = 0
            for folder in folders:
                try:
                    answer = _light_answer(folder, core_driver)
                except Exception:
                    answer = None
                if answer is not None and answer.get("from_reader"):
                    stored += 1
                answers[str(folder)] = answer
            drives = history_mod._fold(_AnswerBook(folders, answers))
            empty, unreadable_other, without_record = _other_folder_counts(
                sessions_dir, set(folders))
        folded = [folder for drive in drives for folder, _answer in drive.copies]
        two_window = sum(1 for drive in drives if len(drive.copies) > 1)
        recorded = 0
        counted = 0
        counted_drives = 0
        other_drivers = 0
        for drive in drives:
            if drive.driver:
                other_drivers += 1
            try:
                _folder, answer = career._primary_copy(drive.copies)
            except Exception:
                continue
            try:
                recorded += career._laps_in(answer)
            except Exception:
                pass
            if answer.get("from_reader"):
                try:
                    counted += len(pb.qualifying(answer))
                    counted_drives += 1
                except Exception:
                    pass
        unreadable_listed = len(set(folders) - set(folded))
        unreadable = unreadable_other + unreadable_listed
        lines.append(f"  Drives {len(drives):,}")
        folder_bits = [f"{len(folders):,} drive folder(s)"]
        if empty:
            folder_bits.append(f"{empty:,} empty folder(s) left out")
        if without_record:
            folder_bits.append(f"{without_record:,} folder(s) without a session record")
        lines.append("  Folders " + "; ".join(folder_bits))
        if two_window:
            lines.append(
                f"  Folded drives {two_window:,} recorded in more than one folder, counted once")
        lines.append(
            f"  Laps recorded {recorded:,} (one recording per drive; link laps left out)")
        if len(drives) == 0 or counted_drives == len(drives):
            lines.append(
                f"  Laps counted {counted:,} (whole, valid, timed laps, from the stored answers)")
        else:
            lines.append(
                f"  Laps counted not reported yet: stored answers cover {stored:,} of "
                f"{len(folders):,} folder(s); the start-up sweep fills the rest in")
        lines.append(
            f"  Other drivers {other_drivers:,} drive(s) belong to another driver and stay out "
            "of your bests")
        lines.append(f"  Could not read {unreadable:,} folder(s)")
        lines.append(f"  Stored answers {stored:,} of {len(folders):,} folder(s) already answered")
        if unreadable:
            errors.append(("pool", f"{unreadable} folder(s) could not be read as a drive"))
    except Exception:
        lines.append("  The sessions folder could not be counted.")
        errors.append(("pool", "the sessions folder could not be counted"))
    return lines


# ------------------------------------------------------------------------------- recorder
def _recorder_lines(state: Mapping[str, Any] | None, secrets: list[str], lost: list[int],
                    errors: list[tuple[str, str]]) -> list[str]:
    lines = ["RECORDER (this window, right now: what it is doing and its last error)"]
    if not isinstance(state, Mapping) or not state:
        lines.append("  State not reported: this window has no recorder attached or it could not "
                     "be read")
        return lines
    recording = bool(state.get("recording"))
    connected = bool(state.get("connected"))
    paused = bool(state.get("paused"))
    lines.append(
        "  State " + ("recording" if recording else "not recording") + ", "
        + ("connected" if connected else "not connected") + ", "
        + ("paused" if paused else "not paused"))
    game = state.get("game_running")
    lines.append("  Game running " + ("yes" if game is True else "no" if game is False
                                      else "not reported"))
    sample = state.get("sample_hz")
    lines.append("  Sample rate " + (f"{float(sample):.1f} Hz" if isinstance(sample, (int, float))
                                     and sample else "not reported"))
    frames = state.get("frames_written")
    lines.append("  Frames written " + (f"{int(frames):,}" if isinstance(frames, (int, float))
                                         else "not reported"))
    poll = state.get("poll") if isinstance(state.get("poll"), dict) else {}
    if poll:
        asks = poll.get("asks_per_s")
        source = poll.get("source_hz")
        margin = poll.get("margin")
        if isinstance(asks, (int, float)) and isinstance(source, (int, float)) and source:
            lines.append(
                f"  Poll {float(asks):.1f} asks a second against {float(source):.1f} Hz "
                f"(margin {float(margin or 0.0):.2f}, shortfall "
                f"{'yes' if poll.get('shortfall') else 'no'})")
    message = _clean(state.get("message"), secrets, lost)
    lines.append(f"  Source {message or 'no message'}")
    error = _clean(state.get("error"), secrets, lost)
    lines.append(f"  Error {error or 'none'}")
    if error:
        errors.append(("recorder", error))
    return lines


# ---------------------------------------------------------------------------------- sweep
def _sweep_lines(sessions_dir: Path, secrets: list[str], lost: list[int],
                 errors: list[tuple[str, str]]) -> list[str]:
    from core import warm

    lines = ["START-UP SWEEP (the background pass over the sessions folder, page timings)"]
    try:
        state = warm.priority_state(sessions_dir)
        redo = warm.redo_state(sessions_dir)
        counters = warm.read_page_counters(sessions_dir)
        page_log = warm.read_page_log()
    except Exception:
        lines.append("  The sweep's state could not be read.")
        errors.append(("sweep", "the start-up sweep state could not be read"))
        return lines

    def flag(value: Any) -> str:
        return "yes" if value is True else "no" if value is False else "not reported"

    lines.append(f"  Running {flag(state.get('running'))}")
    mode = _clean(state.get("mode"), secrets, lost) or "not reported"
    lines.append(f"  Priority {mode} (confirmed: {flag(state.get('confirmed'))})")
    error = _clean(state.get("error"), secrets, lost)
    lines.append(f"  Error {error or 'none'}")
    note = _clean(state.get("note"), secrets, lost)
    if note:
        lines.append(f"  Note {note}")
    of, done = redo.get("of"), redo.get("done")
    lines.append(
        f"  Updating {int(done or 0):,} of {int(of or 0):,} drive(s) "
        f"(running: {flag(redo.get('live'))}, finished: {flag(redo.get('finished'))})")
    page = state.get("page") if isinstance(state.get("page"), dict) else {}
    waits = int(page.get("waits") or 0)
    waited = float(page.get("waited_s") or 0.0)
    slow = int(page.get("stalled") or 0)
    pages = int(page.get("pages") or 0)
    slowest = page.get("stalled_max_s")
    slowest_what = _clean(page.get("stalled_max_what"), secrets, lost)
    if slow and isinstance(slowest, (int, float)):
        lines.append(
            f"  Page waits {waits:,} time(s), {waited:.1f} s; slow pages {slow:,} of {pages:,} "
            f"over 2 s (slowest {float(slowest):.1f} s on {slowest_what or 'a page'})")
    else:
        lines.append(
            f"  Page waits {waits:,} time(s), {waited:.1f} s; slow pages {slow:,} of {pages:,} "
            "over 2 s")
    if isinstance(counters.get("folders"), (int, float)) and isinstance(
            counters.get("seconds"), (int, float)):
        lines.append(
            f"  Last sweep {int(counters['folders']):,} folder(s) in "
            f"{float(counters['seconds']):.1f} s")
    else:
        lines.append("  Last sweep not reported")
    if isinstance(page_log, dict):
        kept = page_log.get("last") if isinstance(page_log.get("last"), list) else []
        lines.append(
            f"  Page timings {int(page_log.get('pages') or 0):,} page(s) recorded, "
            f"{int(page_log.get('stalled') or 0):,} over 2 s, {len(kept):,} recent kept")
    if error:
        errors.append(("sweep", error))
    return lines


# -------------------------------------------------------------------------------- overlay
def _overlay_lines(secrets: list[str], lost: list[int], errors: list[tuple[str, str]]) -> list[str]:
    from core import overlay_feed

    lines = ["OVERLAY (the overlay feed's chosen reference and health)"]
    try:
        settings = overlay_feed.read_settings()
        reference = str(settings.get("reference") or overlay_feed.DEFAULT_REFERENCE)
        label = dict(overlay_feed.REFERENCE_CHOICES).get(reference, reference)
        lines.append(f"  Reference {_clean(reference, secrets, lost)} — {_clean(label, secrets, lost)}")
        lines.append(
            "  Invalid reference allowed "
            + ("yes" if settings.get("allow_invalid") else "no"))
        feed = overlay_feed.current()
        if feed is None:
            lines.append("  Feed not started in this window (no overlay values worked out yet)")
            lines.append("  Error none")
            return lines
        answer = overlay_feed.answer()
        health = answer.get("health") if isinstance(answer.get("health"), dict) else {}
        age = answer.get("age_s")
        lines.append(
            "  Feed running; values "
            + (f"{float(age):.1f} s old" if isinstance(age, (int, float)) else "of unknown age")
            + (", stale" if answer.get("stale") else ", not stale"))
        last_build = health.get("last_build_ms")
        lines.append(
            f"  Refreshes {int(health.get('refreshes') or 0):,}; last build "
            + (f"{float(last_build):.1f} ms" if isinstance(last_build, (int, float))
               else "not reported"))
        error = _clean(health.get("error") or health.get("build_error"), secrets, lost)
        lines.append(f"  Error {error or 'none'}")
        if error:
            errors.append(("overlay", error))
    except Exception:
        lines.append("  The overlay state could not be read.")
        errors.append(("overlay", "the overlay state could not be read"))
    return lines


# --------------------------------------------------------------------- backup and clean-up
def _backup_lines(state_root: Path, backups_dir: Path, secrets: list[str], lost: list[int],
                  errors: list[tuple[str, str]]) -> list[str]:
    from core import backup, thinning

    lines = ["BACKUP AND CLEAN-UP (the newest backup and the last clean-up run)"]
    try:
        rows = backup.list_backups(backups_dir)
    except Exception:
        rows = []
        errors.append(("backup", "the backups folder could not be read"))
    if rows:
        newest = rows[0]
        lines.append(
            f"  Backups {len(rows):,} in the backups folder; newest "
            f"{newest.get('modified_utc', 'unknown time').replace('T', ' ').replace('Z', ' UTC')}, "
            f"{newest.get('human', 'unknown size')}")
    else:
        lines.append("  Backups none in the backups folder yet")
    try:
        log = thinning.read_log(state_root)
        runs = log.get("runs") if isinstance(log.get("runs"), list) else []
        last = runs[-1] if runs and isinstance(runs[-1], dict) else None
        if last is None:
            lines.append("  Clean-up no run recorded yet")
        else:
            refused = last.get("refused") if isinstance(last.get("refused"), list) else []
            unreadable = last.get("unreadable") if isinstance(last.get("unreadable"), list) else []
            at_text = _clean(last.get("at"), secrets, lost).replace("T", " ")
            lines.append(
                f"  Clean-up last run {at_text or 'at an unknown time'}: "
                f"{int(last.get('drives') or 0):,} drive(s), {int(last.get('laps') or 0):,} lap(s) "
                f"removed; {len(refused):,} refused, {len(unreadable):,} unreadable")
            for item in refused[:3] + unreadable[:3]:
                detail = _clean(item, secrets, lost)
                if detail:
                    errors.append(("clean-up", detail))
    except Exception:
        lines.append("  Clean-up state could not be read")
        errors.append(("clean-up", "the clean-up log could not be read"))
    return lines


# ------------------------------------------------------------------------- second screen
def _second_screen_lines(secrets: list[str], lost: list[int]) -> list[str]:
    lines = ["SECOND SCREEN (the tablet listener; its secrets are left out)"]
    try:
        from core import second_screen

        screen = second_screen.current()
        if screen is None:
            lines.append("  Listener not running in this window")
        else:
            scheme = _clean(getattr(screen, "scheme", "") or "http", secrets, lost)
            port = getattr(screen, "port", None)
            polls = getattr(screen, "polls", None)
            poll_last = getattr(screen, "poll_last_s", None)
            text = f"  Listener running on port {port if port is not None else 'unknown'} ({scheme})"
            if isinstance(polls, int):
                text += f"; {polls:,} poll(s) answered"
            if isinstance(poll_last, (int, float)):
                text += f", last {float(poll_last) * 1000.0:.0f} ms"
            lines.append(text)
    except Exception:
        lines.append("  The second screen state could not be read.")
    lines.append("  Token, pairing addresses, certificate and key are left out")
    return lines


def _cpu_log_lines(secrets: list[str], lost: list[int],
                   errors: list[tuple[str, str]]) -> list[str]:
    """The opt-in per-thread CPU log, when `SIMCOACH_THREAD_CPU_LOG` names one.

    Off by default and only read when the environment names a file (the app writes it
    only then). Its path is never printed; only how many lines it holds and any line
    that says `error=`, cleaned like every other dynamic value.
    """
    lines: list[str] = []
    target = os.environ.get("SIMCOACH_THREAD_CPU_LOG", "").strip()
    if not target:
        lines.append("  Thread CPU log off (no file named)")
        return lines
    try:
        raw = Path(target).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        lines.append("  Thread CPU log named but could not be read")
        errors.append(("thread CPU log", "the named log could not be read"))
        return lines
    lines.append(f"  Thread CPU log {len(raw):,} line(s) kept")
    shown = 0
    for line in raw[-200:]:
        if "error=" not in line:
            continue
        detail = _clean(line, secrets, lost)
        if detail:
            errors.append(("thread CPU log", detail))
            shown += 1
        if shown >= 3:
            break
    if not shown:
        lines.append("  Thread CPU log no error line")
    return lines


# -------------------------------------------------------------------------- recent errors
def _error_lines(errors: list[tuple[str, str]]) -> list[str]:
    lines = ["RECENT ERRORS (the error lines the app's own state already keeps)"]
    seen: set[tuple[str, str]] = set()
    shown = 0
    for where, text in errors:
        key = (where, text.lower())
        if key in seen or not text:
            continue
        seen.add(key)
        lines.append(f"  {where}: {text}")
        shown += 1
        if shown >= 8:
            break
    if not shown:
        lines.append("  None in the state above. The console window is not saved to a file "
                     "by Sim Coach.")
    return lines


# -------------------------------------------------------------------------- report build
def build_report(*, app_version: str | None = None,
                 sessions_dir: str | Path | None = None,
                 state_root: str | Path | None = None,
                 backups_dir: str | Path | None = None,
                 service_state: Callable[[], Mapping[str, Any]] | None = None,
                 now: datetime | None = None) -> str:
    """The whole problem report as one plain-text string.

    Every part is read from the app's own state and cleaned before it is put in; a part
    that cannot be read becomes one sentence and one error line, never a failed report.
    `now` is injectable so a test can pin the timestamp; `service_state` is the app's
    own live-state callable (the route passes `core.serve.service_state`).
    """
    from core import state as state_module

    root = Path(state_root) if state_root is not None else state_module.state_root()
    sessions = (Path(sessions_dir) if sessions_dir is not None
                else Path(state_module.project_root()) / "sessions")
    backups = Path(backups_dir) if backups_dir is not None else root / "backups"
    if app_version is None:
        try:
            from core import serve as serve_module

            app_version = serve_module.APP_VERSION
        except Exception:
            app_version = None
    secrets = _known_secrets(root)
    lost = [0]
    errors: list[tuple[str, str]] = []
    moment = now or datetime.now()

    if service_state is None:
        try:
            from core import serve as serve_module

            service_state = serve_module.service_state
        except Exception:
            service_state = None
    live_state: Mapping[str, Any] | None = None
    if service_state is not None:
        try:
            live_state = service_state()
        except Exception:
            live_state = None
            errors.append(("recorder", "the recorder state could not be read"))

    lines: list[str] = [
        REPORT_TITLE,
        f"Made {moment.strftime('%Y-%m-%d %H:%M:%S')} local time on this PC",
        "",
        "WHAT THIS FILE IS",
        "  Sim Coach built this text on this PC from the state it keeps while it runs.",
        "  Sim Coach sends nothing anywhere. Read it first, change or remove anything",
        "  you like, and send it only if you decide to.",
        "",
        "WHAT THIS FILE HOLDS, AND WHY",
        "  versions       the build, file formats, Python, OS and packages: to match the",
        "                 report to the build and environment that wrote it",
        "  pool           drives, laps and unreadable folders: whether a page is slow on",
        "                 few drives or many, and how much is in the sessions folder",
        "  recorder       what the recorder is doing now and its last error",
        "  sweep          the start-up pass over the pool, page timings and last error",
        "  overlay        the overlay feed's chosen reference and health",
        "  backup         the newest backup and the last automatic clean-up run",
        "  second screen  whether the tablet listener runs (its secrets are left out)",
        "  recent errors  the error lines those parts of the app already keep; the app",
        "                 does not save its console window to a file",
        "",
        "WHAT IS LEFT OUT, ON PURPOSE",
        "  Tokens and pairing addresses, certificates and keys, folder and file paths,",
        "  and user names. None of them is needed to read this report.",
        "",
    ]
    lines += _versions_lines(app_version) + [""]
    lines += _pool_lines(sessions, secrets, lost, errors) + [""]
    lines += _recorder_lines(live_state, secrets, lost, errors) + [""]
    lines += _sweep_lines(sessions, secrets, lost, errors)
    lines += _cpu_log_lines(secrets, lost, errors) + [""]
    lines += _overlay_lines(secrets, lost, errors) + [""]
    lines += _backup_lines(root, backups, secrets, lost, errors) + [""]
    lines += _second_screen_lines(secrets, lost) + [""]
    lines += _error_lines(errors) + [""]
    if lost[0]:
        lines.append(f"Redacted {lost[0]:,} item(s): a path, token, name or exception "
                     "class was left out.")
        lines.append("")
    text = "\n".join(lines).rstrip("\n") + "\n"
    # Belt and braces: the fixed text is written to hold nothing forbidden; if a future
    # edit or a strange state puts something in, it is replaced here rather than shipped.
    findings = forbidden_findings(text, secrets)
    if findings:
        kept: list[str] = []
        for line in text.splitlines():
            if forbidden_findings(line, secrets):
                line, count = clean_detail(line, secrets)
                lost[0] += count
            kept.append(line)
        text = "\n".join(kept).rstrip("\n") + "\n"
        if lost[0] and not any(item.startswith("Redacted ") for item in kept):
            text += (f"Redacted {lost[0]:,} item(s): a path, token, name or exception "
                     "class was left out.\n")
    return text


# --------------------------------------------------------------------------------- saving
def report_path(state_root: str | Path | None = None) -> Path:
    """Where **Save report** writes the one file: `<state root>/problem-reports/...`."""
    from core import state as state_module

    root = Path(state_root) if state_root is not None else state_module.state_root()
    return root / REPORTS_DIR / REPORT_NAME


def save_report(text: Any, *, state_root: str | Path | None = None) -> dict[str, Any]:
    """Write the previewed report as one file, and only when the driver presses the button.

    The page sends the exact text it showed, so the file and the preview cannot differ;
    this function refuses anything that is not a report this app made or that carries a
    path, a token, a certificate or a user name (the check is the same `clean_detail`
    rule the builder used). A refusal writes nothing.
    """
    if not isinstance(text, str) or not text.strip():
        raise ReportRefused("there is no report text to save; nothing was written")
    if len(text) > MAX_CHARS:
        raise ReportRefused(f"the report is longer than {MAX_CHARS:,} characters; nothing was written")
    normal = text.replace("\r\n", "\n").replace("\r", "\n")
    if not normal.startswith(REPORT_TITLE):
        raise ReportRefused("that text is not a Sim Coach problem report; nothing was written")
    secrets = _known_secrets(state_root)
    findings = forbidden_findings(normal, secrets)
    if findings:
        raise ReportRefused(
            "the report still holds something it must not (" + ", ".join(findings)
            + "); nothing was written")
    target = report_path(state_root)
    temporary = target.with_name(target.name + ".tmp")
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary.write_text(normal, encoding="utf-8", newline="\n")
        os.replace(temporary, target)
    except OSError:
        try:
            temporary.unlink()
        except OSError:
            pass
        raise
    return {
        "saved": True,
        "name": REPORT_NAME,
        "folder": REPORTS_DIR,
        "bytes": len(normal.encode("utf-8")),
        "sentence": ("saved one file, sim-coach-problem-report.txt, in the problem-reports "
                     "folder inside the Sim Coach folder — nothing was sent"),
    }


# ----------------------------------------------------------------------------------- page
_CSS = """
<style>
.diag .intro { max-width: 48rem; }
.diag .acts { display: flex; flex-wrap: wrap; gap: .6rem; align-items: center; margin: .8rem 0; }
.diag .msg { font-size: .85rem; }
.diag .msg.bad { color: var(--bad); }
.diag .msg.good { color: var(--good); }
.diag pre.report { margin: .5rem 0 1rem; padding: .8rem .9rem; border: 1px solid var(--border);
  border-radius: 8px; background: var(--panel); color: var(--fg); font: .78rem/1.45 ui-monospace,
  SFMono-Regular, Menlo, Consolas, monospace; white-space: pre-wrap; overflow-wrap: anywhere;
  max-height: 70vh; overflow: auto; }
.diag .note { font-size: .82rem; }
.diag h3 { font-size: .95rem; margin: 1rem 0 .2rem; }
@media (max-width: 640px) {
  .diag .acts button { width: 100%; padding: .45rem .6rem; }
  .diag pre.report { font-size: .72rem; max-height: 60vh; }
}
</style>
"""

_JS = r"""
(function () {
  const button = document.getElementById('savereport');
  const preview = document.getElementById('report-preview');
  const message = document.getElementById('savemsg');
  if (!button || !preview) return;
  function say(text, kind) {
    if (!message) return;
    message.textContent = text;
    message.className = 'msg' + (kind ? ' ' + kind : '');
  }
  button.addEventListener('click', async () => {
    button.disabled = true;
    say('saving…', '');
    try {
      const response = await fetch('/api/diagnostics/report', {
        method: 'POST',
        headers: {'content-type': 'application/json'},
        body: JSON.stringify({text: preview.textContent})
      });
      let data = {};
      try { data = await response.json(); } catch (error) { data = {}; }
      if (!response.ok) throw new Error(data.detail || ('HTTP ' + response.status));
      say(data.sentence || 'saved', 'good');
    } catch (error) {
      say('not saved: ' + error.message, 'bad');
    }
    button.disabled = false;
  });
})();
"""


def page_body(report_text: str) -> str:
    """The `/diagnostics` page body: what the file holds and why, the preview, one button.

    The preview is the whole report text, escaped; the script sends exactly that text
    to the save route when the driver presses **Save report**, so the file matches what
    was read. With scripts off the preview still works and the note says how to copy it.
    """
    escaped = html.escape(report_text)
    return (
        "<div class='diag'>" + _CSS +
        "<h2>Problem report</h2>"
        "<p class='intro'>When something does not work, this page (Sim Coach&rsquo;s diagnostics) "
        "puts what Sim Coach knows about this PC into one plain-text report. Read it below "
        "first. <strong>Sim Coach sends nothing anywhere</strong>: the <strong>Save report</strong> "
        "button writes one "
        "file into the <strong>problem-reports</strong> folder inside the Sim Coach folder, "
        "and you decide whether to send that file to anyone.</p>"
        "<p class='intro muted note'>The report holds the versions, the size of the sessions "
        "pool, the recorder and overlay state, the start-up sweep, the newest backup and the "
        "error lines the app already keeps. Tokens, pairing addresses, certificates, folder "
        "and file paths and user names are left out on purpose; the report says what it holds "
        "and why before the numbers start.</p>"
        "<h3>Preview — this is the whole file</h3>"
        f"<pre class='report' id='report-preview' tabindex='0'>{escaped}</pre>"
        "<p class='acts'><button id='savereport' title='writes sim-coach-problem-report.txt into "
        "the problem-reports folder inside the Sim Coach folder; nothing is sent'>Save report"
        "</button>"
        "<span id='savemsg' class='msg' role='status'></span></p>"
        "<noscript><p class='muted note'>Saving the file needs the page&rsquo;s script. The "
        "preview above is the whole report: select its text and copy it instead.</p></noscript>"
        "<p class='muted note'>Reading this page writes nothing. The report file is written "
        "only after you press <strong>Save report</strong>, and nothing is sent either way.</p>"
        "<p class='muted'><a href='/'>← this run</a> · <a href='/history'>History</a> · "
        "<a href='/career'>Career</a> · <a href='/backup'>Back up and restore</a></p>"
        "<script>" + _JS + "</script>"
        "</div>"
    )
