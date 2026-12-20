"""The session folder as a filesystem object (CONTRACT.md §2, R1, R2, R6)."""

from __future__ import annotations

import json
import os
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from core.contract import FORMAT_VERSION, SessionMeta, session_folder_name
from core import driver
from core import verdicts as verdict_cache

SESSION_JSON = "session.json"
RAW_CSV = "raw.csv.gz"
CHANNELS_JSON = "channels.json"
LAPS_DIR = "laps"
RECOVERABLE = (SESSION_JSON, RAW_CSV, CHANNELS_JSON)

_JSON_WRITE_LOCK = threading.Lock()   # two recorder threads write session.json; see write_json_atomic


# ------------------------------------------------------------------------------------------------
# A page answers from what is stored (v0.3.32)
# ------------------------------------------------------------------------------------------------
#: The rig's finding, in one sentence: *"the page arrives ready and is never blocked by the slowest
#: part"* (`2026-12-03_speed-analysis.md` §3 D). Until v0.3.32 a page that found a folder's answer
#: missing or stale **worked it out on its own path**: the first History after an install spent
#: 114.69 s building the newest drives' answers while the background sweep built the same answers
#: beside it, and a Report during the sweep took 36.27 s (`2026-12-07_v0.3.31_rig-check.md`).
#:
#: So a page render marks its thread here (`stored_only`), and `_reader_answer` — the one place a
#: folder's answer is decided — answers from what is on disk, stale answers included, and marks the
#: row. It computes on a page path only when **nothing else is going to**: no live background sweep
#: for this pool (`core.warm.redo_live`), which is a test, an export, or a driver who turned the
#: sweep off (`SIMCOACH_WARM=0`). A page then answers slowly and correctly rather than showing a row
#: no one will ever fill.
_STORED_ONLY = threading.local()


@contextmanager
def stored_only(what: str = "a page") -> Any:
    """Answer this thread's asks from what is stored; never work out what the sweep will.

    A context, not a global: the recorder, the sweep and the tests share this module, and only a
    render says "the driver is waiting". Nested renders are one render (the depth, like
    `core.warm.serving_page`), so a page that asks for another page's answer does not lose the mode.
    """
    depth = getattr(_STORED_ONLY, "depth", 0)
    _STORED_ONLY.depth = depth + 1
    try:
        yield
    finally:
        _STORED_ONLY.depth = depth


def stored_only_now() -> bool:
    """Is this thread inside a page render (`stored_only`)? Asked by the stores."""
    return getattr(_STORED_ONLY, "depth", 0) > 0


def stored_ok() -> bool:
    """May this ask answer from a record of **another rule version** — because a redo will replace it?

    The one question every store asks a page: *is there something coming that makes this answer
    current again?* Inside a render with a live sweep, yes — serve the stored answer, mark the row
    (`core.session._reader_answer`, `core.serve.analysis_report`, `analysis.theory._sync_ideal`).
    Outside one, no: the page works the answer out exactly as v0.3.31 did, because nothing else will,
    and a page showing last version's numbers for ever is worse than a slow one (§13 D1).
    """
    return stored_only_now() and _redo_live()


def _redo_live() -> bool:
    """Is a background pass running for this pool — one that will fill what a page is missing?

    The sweep's own claim is the answer (`core.warm.live_claim`): a pid that is still there and a
    heartbeat that is not stale. No claim means no sweep, and then a page computing is not the fault
    the rig measured — it is the only thing that will ever answer.
    """
    try:
        from core import warm

        return warm.redo_live()
    except Exception:                       # a build without the sweep: the page answers as before
        return False


def project_root() -> Path:
    return Path(__file__).resolve().parent.parent


def sessions_dir() -> Path:
    return project_root() / "sessions"


def lap_csv_name(number: int) -> str:
    return f"lap_{number:03d}.csv"


@dataclass
class SessionFolder:
    root: Path
    meta: SessionMeta

    @property
    def path(self) -> Path:
        return self.root

    @property
    def name(self) -> str:
        return self.root.name

    def lap_csv_path(self, number: int) -> Path:
        """Where a lap's **text** file goes — the shape a drive recorded before G55 has, and what
        `ingest.recover` rebuilds. A record's own path is `lap_record_path(lap_csv_path(n))`."""
        return self.root / LAPS_DIR / lap_csv_name(number)

    def lap_path(self, number: int) -> Path:
        """The lap's own file: its **record** (`lap_NNN.colz`, since G55) when it has one, else the
        text lap file a drive recorded before this build carries.

        A lap that does not exist yet answers with the record, because that is what a recording
        writes: the frame thread never formats text, so there is no CSV to open. Every reader in the
        project names a lap this way, which is why `laps.columns.load` resolves a `.csv` name to the
        record beside it — the name the app has always used keeps working.
        """
        from laps.columns import lap_file_of

        return lap_file_of(self.root / LAPS_DIR / lap_csv_name(number))

    def write_meta(self) -> None:
        write_json_atomic(self.root / SESSION_JSON, meta_to_dict(self.meta))

    def write_channels(self, channels: dict[str, Any]) -> None:
        write_json_atomic(self.root / CHANNELS_JSON, channels)


def write_json_atomic(path: Path, payload: Any, *, durable: bool = True) -> None:
    """Write JSON so a reader never sees a half file, and a locked file never kills a session.

    Windows refuses `os.replace` with PermissionError while any handle holds the target — Explorer's
    preview pane, Defender, or our own `/api/sessions` reader. The file is rewritten at every lap and
    every 600 rows, so a single transient lock used to end the session and split it in two.

    Since the recorder has a writer thread, two threads write `session.json`: the frame thread adopts
    metadata in `update_from_source`, the writer rewrites it at every flush and every lap. They used
    to share one tmp name, so one call could replace the file the other was still filling and the
    second `os.replace` then raised FileNotFoundError (not caught — it is a bug, not a lock). The
    writes are serialised, and each call writes its own tmp name so a second process (a `recover`
    run, a second app) is not a collision either.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f"{path.suffix}.{os.getpid()}-{threading.get_ident()}.tmp")
    with _JSON_WRITE_LOCK:
        with tmp.open("w", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(payload, indent=2, sort_keys=True) + "\n")
            handle.flush()
            # LOCAL FIX L49: `durable=False` is for a file that can be worked out again (a drive's
            # stored page record). Waiting for the disk cost 0.23 s a drive on the rig's HDD. A
            # recording's own files are always flushed to the disk.
            if durable:
                os.fsync(handle.fileno())
        _replace_with_retry(tmp, path)


def _replace_with_retry(tmp: Path, path: Path, attempts: int = 20, delay_s: float = 0.02,
                        *, in_place: bool = True) -> None:
    """Replace `path` with `tmp`, retrying while Windows says the target is held.

    `in_place=False` is for `ingest.recover.rewrite_raw`, whose target is `raw.csv.gz` (F5, rig
    v0.3.3 §1). For a JSON file, writing in place when the retries run out is the lesser evil: a
    reader may see it mid-write for an instant, which beats losing the session. For the raw stream
    it is the worst possible outcome — that in-place write, performed while another writer held the
    file at its old offset, is precisely what shortened the 16:03 drive and left a NUL run and a
    headerless deflate fragment behind it. So a caller that says `in_place=False` gets a
    `PermissionError` instead, and its original file is untouched.
    """
    for attempt in range(attempts):
        try:
            os.replace(tmp, path)
            return
        except PermissionError as exc:
            if attempt == attempts - 1:
                if not in_place:
                    raise PermissionError(
                        f"could not replace {path.name} after {attempts} attempts: {exc}") from exc
                break
            time.sleep(delay_s)
    # The lock outlived the retries: write in place. A reader may see it mid-write for an instant,
    # which is far better than losing the session.
    path.write_text(tmp.read_text(encoding="utf-8"), encoding="utf-8", newline="\n")
    tmp.unlink(missing_ok=True)


#: LOCAL FIX L72 (rig 2026-12-11): how long a read waits for a file that is being replaced.
READ_HELD_ATTEMPTS = 25
READ_HELD_DELAY_S = 0.004


def read_json(path: Path) -> Any:
    """Read one JSON file — waiting out the instant in which Windows is replacing it.

    LOCAL FIX L72 (rig 2026-12-11). The recorder rewrites `session.json` by replacing it
    (`_replace_with_retry`), and while that replace is in flight Windows refuses to open the file:
    `PermissionError`. The writer has always retried; the reader did not, so a page, the warm-up or
    a test that read a live drive at that instant failed (seen once in
    `test_frame_gap.py::test_the_stats_say_the_gate…`; reproduced here with one thread replacing
    and one reading: 321 and 290 refused reads in 325 and 330 replacements). The read is asked again
    for up to `READ_HELD_ATTEMPTS × READ_HELD_DELAY_S` = 0.1 s — a replace takes a fraction of a
    millisecond — and a file that is still refused after that raises exactly as before. A missing
    file, or one that is not JSON, is not waited for.
    """
    # utf-8-sig: Notepad and PowerShell 5 write a BOM, and a driver editing session.json is expected
    path = Path(path)
    for attempt in range(READ_HELD_ATTEMPTS):
        try:
            text = path.read_text(encoding="utf-8-sig")
            break
        except PermissionError:
            if attempt == READ_HELD_ATTEMPTS - 1 or path.is_dir():
                raise
            time.sleep(READ_HELD_DELAY_S)
    return json.loads(text)


def lap_length_m(payload: Any) -> float:
    """How far a timed lap of this drive runs, metres; 0.0 when the drive does not say.

    `payload` is a `session.json`. The track's length is the answer on every layout whose finish is
    its start. On one where they are two places the timed lap is shorter than the track, and the
    recording says how far it runs (`SessionMeta.lap_length_m`): every question about a **whole lap**
    is asked of this number. What is asked of the track itself (its map, its corner names) keeps
    `track_length_m`.
    """
    if not isinstance(payload, dict):
        return 0.0
    for name in ("lap_length_m", "track_length_m"):
        value = payload.get(name)
        if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0:
            return float(value)
    return 0.0


def is_invalid_lap(lap: dict[str, Any]) -> bool:
    """Is this row a lap that does not count? A `link` is not valid either, and it is not a lap."""
    return not lap.get("valid") and lap.get("type") != "link"


def row_class(lap: dict[str, Any]) -> str:
    """The class of a lap's table row: none for a valid lap, `bad` for an invalid one, `link` for the
    road between a layout's finish and its start."""
    if lap.get("valid"):
        return ""
    return " class=bad" if is_invalid_lap(lap) else " class=link"


def meta_to_dict(meta: SessionMeta) -> dict[str, Any]:
    return {
        "track": meta.track,
        "layout": meta.layout,
        "car": meta.car,
        "car_class": meta.car_class,
        "date_utc": meta.date_utc,
        "game": meta.game,
        "source": meta.source,
        "sample_hz": meta.sample_hz,
        "track_length_m": meta.track_length_m,
        # only on a layout whose finish is not its start: every other drive's file is what it was
        **({"lap_length_m": meta.lap_length_m} if meta.lap_length_m > 0 else {}),
        "format_version": meta.format_version,
        "laps": [
            {
                "number": lap.number,
                "time_s": lap.time_s,
                "sector_times_s": lap.sector_times_s,
                "valid": lap.valid,
                "type": lap.type,
                "conditions": lap.conditions,
                **({"reason": lap.reason} if getattr(lap, "reason", None) else {}),
                # G45: written only when the recorder clocked the lap; a lap without it is exactly
                # the lap it was before, so this stays additive to format 1 (§14)
                **({"ended_utc": lap.ended_utc} if getattr(lap, "ended_utc", None) else {}),
                # LOCAL FIX L66: the game's own lap time, only where the source gave one
                **({"game_lap_time_s": lap.game_lap_time_s}
                   if getattr(lap, "game_lap_time_s", None) is not None else {}),
                # LOCAL FIX L67: the recorder's own measurement, only where `time_s` is the game's
                **({"app_time_s": lap.app_time_s}
                   if getattr(lap, "app_time_s", None) is not None else {}),
            }
            for lap in meta.laps
        ],
        "warnings": list(meta.warnings),
        "channels_source": meta.channels_source,
        "recorder_stats": dict(meta.recorder_stats),
    }


def meta_from_dict(payload: dict[str, Any]) -> SessionMeta:
    from core.contract import LapSummary

    version = int(payload.get("format_version", FORMAT_VERSION))
    if version > FORMAT_VERSION:
        raise ValueError(
            f"this session was written with lap-file format {version}; this build reads {FORMAT_VERSION}. "
            "A newer Sim Coach is needed for it."
        )

    laps = [
        LapSummary(
            number=int(item.get("number", 0)),
            time_s=item.get("time_s"),
            sector_times_s=list(item.get("sector_times_s") or []),
            valid=bool(item.get("valid", False)),
            type=item.get("type", "timed"),
            conditions=dict(item.get("conditions") or {}),
            reason=item.get("reason"),
            ended_utc=item.get("ended_utc"),
            game_lap_time_s=item.get("game_lap_time_s"),
            app_time_s=item.get("app_time_s"),
        )
        for item in payload.get("laps", [])
    ]
    return SessionMeta(
        track=payload.get("track", ""),
        layout=payload.get("layout", ""),
        car=payload.get("car", ""),
        car_class=payload.get("car_class", ""),
        date_utc=payload.get("date_utc", ""),
        game=payload.get("game", ""),
        source=payload.get("source", ""),
        sample_hz=float(payload.get("sample_hz") or 0.0),
        track_length_m=float(payload.get("track_length_m") or 0.0),
        format_version=int(payload.get("format_version", FORMAT_VERSION)),
        laps=laps,
        warnings=list(payload.get("warnings") or []),
        channels_source=payload.get("channels_source", "measured"),
        recorder_stats=dict(payload.get("recorder_stats") or {}),
        lap_length_m=float(payload.get("lap_length_m") or 0.0),
    )


def new_session_folder(base: Path, meta: SessionMeta) -> SessionFolder:
    stem = session_folder_name(meta.date_utc or "1970-01-01T00:00:00Z", meta.game, meta.track, meta.car)
    candidate = Path(base) / stem
    suffix = 2
    while candidate.exists():
        candidate = Path(base) / f"{stem}-{suffix}"
        suffix += 1
    (candidate / LAPS_DIR).mkdir(parents=True, exist_ok=True)
    folder = SessionFolder(root=candidate, meta=meta)
    folder.write_meta()
    return folder


def is_drive(root: Path) -> bool:
    """Is this folder one of the driver's drives: `session.json` **and** its rows?

    The rows are the stream (`raw.csv.gz`, every drive recorded before G55) **or** the laps
    (`laps/`, every drive recorded since and every drive `ingest.convert` converted) — L21, rig
    2026-12-04. Asking for the stream alone hid every new recording and every converted drive from
    the PB, the ideal, History and the warm sweep: after the rig's conversion the PB pool held 16 of
    59 folders and the all-time best fell 7:21.171 → 7:32.920. A folder with neither is an empty
    session (opened, then ended straight away), which is not a drive.

    The laps half is a directory listing, not a parse: `new_session_folder` makes `laps/` when the
    folder opens, so the folder counts only once a lap file has landed in it.
    """
    root = Path(root)
    if not (root / SESSION_JSON).is_file():
        return False
    if (root / RAW_CSV).is_file():
        return True
    try:
        next(iter((root / LAPS_DIR).iterdir()))
    except (OSError, StopIteration):
        return False
    return True


def list_session_folders(base: Path | None = None) -> list[Path]:
    base = Path(base) if base is not None else sessions_dir()
    walk = current_walk()
    if walk is not None:
        #: **One request is one look at the disk** (`one_walk`): a page asks this listing once per
        #: folder it prints, and on the rig that was 1,153 walks and 379,147 `stat` calls in one
        #: History render.
        key = str(base)
        if key not in walk.folders:
            walk.folders[key] = _folders_on_disk(base)
        return list(walk.folders[key])
    return _folders_on_disk(base)


def _folders_on_disk(base: Path) -> list[Path]:
    """The listing as it really is, right now: one `iterdir` and one `is_drive` per entry."""
    if not base.is_dir():
        return []
    return sorted((p for p in base.iterdir() if p.is_dir() and is_drive(p)), reverse=True)


# ------------------------------------------------------------------------------------------------
# one walk per request (v0.3.31)
# ------------------------------------------------------------------------------------------------
# The rig's History page was **30.3 s every time with the PC idle** (2026-12-07), and its cProfile
# was unambiguous: `list_session_folders` called **1,153 times** in one render of 89 folders,
# `is_drive` 102,617 times, **379,147 `stat` calls (14.8 s)** and 70,333 `listdir` calls on the HDD.
# Here the same render on a 90-folder pool was 668,007 `stat` calls and 964 walks — one walk per
# folder **per answer about another folder**:
#
#   `_entries` → `summary(folder)` → `_with_record` → `list_session_folders(folder.parent)`
#   → `pb.record_answers` → `pb._native_signature(folder.parent)` (a walk of its own)
#   → `pb._record_candidates` → `summary(other)` … which starts the same chain for its own folder.
#
# Nothing in that chain wants a *different* answer per folder: one render is one view of the pool,
# and a pool that moves while a page is being drawn is a page with two answers on it. So a request
# takes **one walk** — the folder listing, each folder's identity (`_folder_key`), each folder's
# answer (`summary`) — and the rest of the render reads that walk. Measured on a 90-folder pool of
# the development drives: warm History **3.06 s → 0.14 s**, **668,015 → 11,827 `stat` calls**,
# **964 walks → 1** (the full table is in that release's report).
#
# It is opt-in (`one_walk`), which is what keeps every other caller exactly as it was: the test that
# makes a folder and lists it, the sweep, the recorder, `ingest.convert`'s patch of this very
# function. Only the two page routes hold a walk open, because only they ask a hundred questions at
# once.
#:
#: How long one walk may stand in for the disk. A page is a second, and a streamed page takes one walk
#: per chunk (`core.serve.session_page_parts`). A request whose client vanished can leave a generator
#: unclosed, and a snapshot that never expires would be a thread answering from the past for ever — so
#: a walk older than this is simply not a walk any more, and the next question reads the disk.
MAX_WALK_S = 120.0

_WALKS = threading.local()


class Walk:
    """One request's look at the sessions folders: everything it was told, asked once.

    Held per thread in `_WALKS` and never shared, so the sweep's own thread (which must see the
    folder it is recording into) and a page's thread cannot answer for each other. Every dict is
    filled on demand: a page that only lists folders pays for the listing, not for the answers.
    """

    __slots__ = ("started", "folders", "keys", "answers", "memo")

    def __init__(self) -> None:
        self.started = time.monotonic()
        self.folders: dict[str, list[Path]] = {}
        self.keys: dict[str, tuple[Any, ...] | None] = {}
        self.answers: dict[str, dict[str, Any]] = {}
        #: Anything a page wants asked once that this module knows nothing about — `laps.pb` keeps
        #: its native/copy index under `"native"`. A dict of dicts so the walk stays a walk and not
        #: a list of every cache in the build.
        self.memo: dict[str, dict[str, Any]] = {}


def _walk_stack() -> list[Walk]:
    stack = getattr(_WALKS, "stack", None)
    if stack is None:
        stack = _WALKS.stack = []
    return stack


def current_walk() -> Walk | None:
    """The walk this thread is inside, or `None` (every caller outside a page reads the disk)."""
    stack = _walk_stack()
    if not stack:
        return None
    walk = stack[-1]
    if time.monotonic() - walk.started > MAX_WALK_S:
        stack.remove(walk)                   # a walk nobody closed: the disk answers again
        return None
    return walk


@contextmanager
def one_walk() -> Any:
    """Take one look at the sessions folders for the length of one request.

    Nested is one look, not two (the inner asks the outer's snapshot): `serve.history` opens one and
    `_keep_pool_answers` inside it must not open a second, or the page would be drawn from two
    views of the pool.

        with session.one_walk():
            html = serve.history()
    """
    stack = _walk_stack()
    outer = stack[-1] if stack else None
    walk = outer if outer is not None else Walk()
    stack.append(walk)
    try:
        yield walk
    finally:
        try:
            stack.remove(walk)
        except ValueError:      # expired by `current_walk` mid-page (> `MAX_WALK_S`): already gone
            pass


#: How far a lap file's save time may sit from the end of the lap it closes before one folder's save
#: times stop being a clock (G45). The recorder writes the lap file when the lap's last frame is in, on
#: its own writer thread, so a lap file is a second or two late — but it can never be far *before* the
#: lap it holds finished, and that is the half this slack tests. Measured on the development
#: drives: the Imola native window writes lap 6 two and a half seconds earlier than its own clock
#: says, and a folder that travelled through a zip carries save times rounded to whole odd seconds (the
#: DOS timestamp), which puts another second on each end. Five covers both and is still a hundredth of
#: the shortest lap here, so a copied folder — every file written within milliseconds of every other —
#: fails the test by three orders of magnitude.
CLOCK_LAG_S = 5.0

#: How many steps of "this lap ended at least its own length after the one before" make one folder's
#: save times a **sequence** rather than a copy. One step is one coincidence; the rig's evidence for
#: one drive is four laps of it. A folder copied by `shutil` or unpacked from a zip writes every lap
#: file within milliseconds of every other, which fails the very first step — and a rule that let that
#: through would pair every drive on the machine with every other (G45).
CLOCK_STEPS = 2


def _moment(text: Any) -> datetime | None:
    """An ISO-8601 timestamp as an aware UTC datetime, or None when it cannot be read."""
    if not text:
        return None
    try:
        moment = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment.replace(tzinfo=timezone.utc) if moment.tzinfo is None else moment.astimezone(timezone.utc)


def _iso(moment: datetime | None) -> str | None:
    return None if moment is None else moment.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def lap_clock(folder: Path, laps_payload: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """When every lap of one folder **ended** on the wall clock, and whether that is real evidence.

    The question this answers is G45's: were these two folders recording at the same time? `t_s`
    restarts at 0 in every lap file and `date_utc` plus the summed lap times drifts by hours (a pause,
    a pit stop and a menu are not counted), so neither says when a lap ended. Two things do:

    * **`ended_utc` on the lap entry** — written by the recorder when it finished the lap file. This is
      the clock every new drive states (CONTRACT §14: an optional field, so format 1 still);
    * **the lap file's own save time** (`stat().st_mtime`) for a drive recorded before that field
      existed. On the rig these are the save times the G45 table was read from.

    **A clock is only evidence when it is a sequence.** In one folder, lap *n* is written when lap *n*
    ends, so it must be written at least its own length after lap *n−1*: `t(n) − t(n−1) ≥ time_s(n) −
    CLOCK_LAG_S` (a pause only makes the gap longer, so this is a lower bound and pauses are safe).
    A folder that was **copied** has one save time stamped on every lap file — or a millisecond apart,
    in the order the copy was written — and says nothing about when anything happened; `usable` is
    False for it and the pairing falls back to the lap times alone (`laps.pb`). `why` is the one
    sentence saying which test failed, for a page or a test to print.

    **The clock is the longest sequential run of a folder, not all of it** (G45, rig 2026-12-03 H2).
    The native 16:03 folder's lap files 1–7 were all saved at 19:02:45–54 (they were rewritten
    together, probably when the SimHub window was restarted), while laps 8–17 are a real sequence
    (19:22:56 … 22:17:34). Reading the folder whole refused the whole clock, and two laps that pair
    on the clock (13/14 ↔ 3/4) were then judged by the exact-to-0.1 s rule instead. So `_clock_sequence`
    finds the runs whose every step passes, keeps the longest of them, and drops the lap at each end
    of it whose own moment is the failing side of a step — a copy block's last lap is not on the
    clock although the step *out* of it happens to be long enough. `usable` is True when that run has
    `CLOCK_STEPS` steps, and `why` then says which part of the folder is its clock and why the rest is
    not. A lap outside the run carries `"clock": False`, and the pairing must not read its time.

    Returns `{"usable": bool, "why": str, "run": [numbers], "laps": [{"number", "time_s",
    "ended_utc", "from", "clock"}]}`, where `from` is `"recorded"` (the lap entry), `"file"` (the lap
    file's save time) or `""` (no clock at all — the lap file was deleted or never written), and
    `clock` says whether that lap's moment is part of the folder's clock.
    """
    laps_dir = Path(folder) / LAPS_DIR
    rows: list[dict[str, Any]] = []
    moments: list[datetime | None] = []
    for entry in laps_payload or []:
        if not isinstance(entry, dict):
            continue
        number = int(entry.get("number") or 0)
        if number <= 0:
            continue
        time_s = entry.get("time_s")
        rows.append({"number": number,
                     "time_s": float(time_s) if isinstance(time_s, (int, float)) else None})
        moment, source = _moment(entry.get("ended_utc")), "recorded"
        if moment is None:
            source = "file"
            try:
                moment = datetime.fromtimestamp((laps_dir / lap_csv_name(number)).stat().st_mtime,
                                                tz=timezone.utc)
            except (OSError, ValueError):
                moment = None
        if moment is None:
            source = ""
        rows[-1].update({"ended_utc": _iso(moment), "from": source})
        moments.append(moment)
    order = sorted(range(len(rows)), key=lambda index: rows[index]["number"])
    rows = [rows[index] for index in order]
    moments = [moments[index] for index in order]
    usable, why, trusted = _clock_sequence(rows, moments)
    for row in rows:
        row["clock"] = row["number"] in trusted
    return {"usable": usable, "why": why, "run": [row["number"] for row in rows if row["clock"]],
            "laps": rows}


def _clock_sequence(rows: list[dict[str, Any]],
                    moments: list[datetime | None]) -> tuple[bool, str, set[int]]:
    """Did this folder's lap times advance by the laps themselves? `(usable, why, the laps on it)`.

    Every step is one lap: the next lap file must be written *later* than this one, and at least by
    the length of the lap it holds (`CLOCK_LAG_S` of slack for the writer's own delay). A copy fails
    at once — every file written together, or in copy order — and a folder with fewer than
    `CLOCK_STEPS` steps carries no evidence either way and is refused rather than trusted.

    **The longest sequential run is the clock** (rig 2026-12-03, H2): a folder is not thrown away
    because part of it was rewritten together. Each run of consecutive laps whose every step passes
    is a candidate, and only the laps *strictly inside* the longest one are trusted — the lap at
    either end of it sits next to a failing step, which is what a copy block's edge looks like. The
    third answer is therefore a set of lap numbers, and only those laps' moments may be used to pair
    two folders.
    """
    known = [(row, moment) for row, moment in zip(rows, moments) if moment is not None]
    if len(known) < 2:
        return False, ("no two of its laps carry a clock at all, so its lap files' save times say "
                       "nothing about when the laps ended"), set()
    passes: list[bool] = []
    first_failure: str | None = None
    for position in range(1, len(known)):
        before, start = known[position - 1]
        after, end = known[position]
        gap = (end - start).total_seconds()
        own = after.get("time_s")
        ok = gap > 0.0
        if not ok:
            message = (f"lap {after['number']} was written before lap {before['number']} ended "
                       f"({_iso(start)} then {_iso(end)}), so its save times are a copy time, "
                       f"not a sequence of laps")
        elif isinstance(own, (int, float)) and gap < float(own) - CLOCK_LAG_S:
            ok = False
            message = (f"lap {after['number']} of {float(own):.3f} s was written {gap:.0f} s "
                       f"after lap {before['number']} was, so its save times advance faster "
                       f"than the laps and are a copy time, not a sequence of laps")
        passes.append(ok)
        if not ok and first_failure is None:
            first_failure = message
    # every maximal run of passing steps, as (first lap of the run, last lap of the run), indices
    # into `known`; a step that fails separates two runs
    runs: list[tuple[int, int]] = []
    start = None
    for position, ok in enumerate(passes, start=1):
        if ok and start is None:
            start = position - 1
        elif not ok and start is not None:
            runs.append((start, position - 1))
            start = None
    if start is not None:
        runs.append((start, len(known) - 1))
    # the longest run, and only the laps with a passing step on both sides of them: the first lap of
    # a run whose step in failed is the last lap of the block before it, and the last lap of a run
    # whose step out failed is the first lap of the block after it
    best_laps: list[int] = []
    best_run: tuple[int, int] | None = None
    for first, last in runs:
        low = first + (1 if first > 0 else 0)
        high = last - (1 if last < len(known) - 1 else 0)
        if high - low < 1:                     # no passing step left between trusted laps
            continue
        if best_run is None or (high - low) > (best_run[1] - best_run[0]):
            best_run = (low, high)
            best_laps = [row["number"] for row, _moment_ in known[low:high + 1]]
    if best_run is None:
        if first_failure is not None:
            return False, first_failure, set()
        steps = len(known) - 1
        return False, (f"only {steps} lap of it is followed by another, so its save times are not a "
                       f"sequence anyone could time a lap against"), set()
    trusted = set(best_laps)
    steps = best_run[1] - best_run[0]
    if steps < CLOCK_STEPS:
        # a run of two laps is one step: it could be one coincidence, and `CLOCK_STEPS` says so
        return False, (f"its longest run of lap files written in the laps' own order is "
                       f"{len(best_laps)} laps (laps {best_laps[0]}–{best_laps[-1]}), which is not a "
                       f"sequence anyone could time a lap against"
                       + (f": {first_failure}" if first_failure else "")), set()
    if len(trusted) == len(known):
        return True, "", trusted
    return True, (f"laps {best_laps[0]}–{best_laps[-1]} of it are a sequence, so that run is its "
                  f"clock" + (f": {first_failure}" if first_failure else "")), trusted


def summary(folder: Path) -> dict[str, Any]:
    """A SessionSummary for /api/sessions (CONTRACT.md §10) — once per request, then kept.

    **Why a memo and not just a faster read** (v0.3.31): one History render asks for one folder's
    answer ten times over, because a SimHub window's record is decided by comparing it with the
    natives of its drive (`laps.pb._record_candidates` yields `summary(other)`), so 19 copies over a
    90-folder pool asked for 893 answers — and each answer walked the whole pool twice. Inside
    `one_walk()` the answer is taken once per folder and handed back; outside it nothing changes and
    every call reads the folder, which is what the recorder and the tests rely on.

    The answer is copied on the way out (`dict(...)`) so a page that edits its own row cannot edit
    the one the next folder is about to be compared with; `lap_details` and the nested dicts are
    read-only in every caller (`core.serve._session_blocks`, `laps.pb._verdict`).
    """
    folder = Path(folder)
    token = current_walk()
    if token is None:
        return _summary_on_disk(folder)
    key = str(folder)
    if key not in token.answers:
        token.answers[key] = _summary_on_disk(folder)
    return dict(token.answers[key])


def _summary_on_disk(folder: Path) -> dict[str, Any]:
    """`summary`'s answer read from the folder, right now.

    **The type and validity of every lap are the folder reader's**, not `session.json`'s own claim
    (G8d, and the "History and Report disagree" defect of the 2026-11-30 rig check §4): History
    listed the native Imola lap 1 as `timed` — read straight out of `session.json` — while the
    Report typed the same lap `out` (it began in the pit lane at 28 m, G8a), and the old SimHub
    folder `2026-11-29_1604_…` showed lap 11 as `valid: true, type: "timed"` with `time_s: 0.022318`
    because a wrap at the line was written as a lap. `laps.read.classify_folder(lean=True)` is the
    same module and the same rule the Report's lap table reads (`analysis.report._read_folder_facts`),
    so the two pages cannot print two answers for one lap. `best_lap_s` goes through
    `laps.classify.best_stated_lap`: the fastest lap this folder may *claim*, so a sub-second "lap"
    can never be the best whatever build wrote the folder, and a lap whose recorded time cannot be a
    whole lap of the track (below `classify.plausible_lap_floor_s`) is named as such instead of
    becoming the number every other lap is compared with.

    `lap_details` (additive, §2 R2) is what History prints, one entry per lap — `number`, `type`,
    `valid`, `usable`, `time_s`, `coverage`, `why_not` — and `lap_source` says where those answers
    came from. A folder that is still being written is summarised from its own claims
    (`"session.json"`): the reader's verdict needs a finished folder, and a live stream would be
    re-read at every flush.

    The reader is imported lazily and never fatally: `core` imports nothing project-internal at
    import time (§12), and a build without `/laps` still lists every session from `session.json` —
    which is then named as the weaker source instead of being passed off as a verdict.

    **A finished folder is answered once, not once per start-up** (G15): the reader's answer is
    written to `core.verdicts`' cache under the folder's identity, so the first page after a restart
    costs a small JSON read per session instead of a lean read of every recording on disk (45.7 s
    for the rig's 17 sessions, and `start.bat` opens the browser on exactly that page). A folder that
    is still being recorded is never stored: its answer is `session.json`'s own claim and it changes
    at every lap.
    """
    try:
        from laps.classify import best_stated_lap, impossible_lap_time
        from laps.authority import lap_answers
    except ImportError:                    # a build without /laps: the recorded claim, and only it
        return _summary_from_claims(Path(folder))

    folder = Path(folder)
    payload = read_json(folder / SESSION_JSON)
    laps_payload = [lap for lap in (payload.get("laps") or []) if isinstance(lap, dict)]
    length = lap_length_m(payload)
    answer = _reader_answer(folder, laps_payload, length, best_stated_lap=best_stated_lap,
                            impossible_lap_time=impossible_lap_time)
    return _with_record(folder, {
        "session_id": folder.name,
        "game": payload.get("game"),
        "track": payload.get("track"),
        "layout": payload.get("layout"),
        "car": payload.get("car"),
        "car_class": payload.get("car_class"),
        "date_utc": payload.get("date_utc"),
        "source": payload.get("source"),
        "track_length_m": payload.get("track_length_m"),
        **({"lap_length_m": payload["lap_length_m"]} if payload.get("lap_length_m") else {}),
        "laps": len(laps_payload),
        "conditions": sorted({
            (lap.get("conditions") or {}).get("label") for lap in laps_payload
        } - {None}),
        # G45: each lap's end on the wall clock, and whether this folder's save times are a sequence
        # rather than a copy — the evidence two windows of one drive are recognised by
        "lap_clock": lap_clock(folder, laps_payload),
        **answer,
        #: whose drive this is (`core.driver`): "" for the owner's own drive, the name a drive was
        #: given, or a key of its own when its `driver.json` cannot be read. Read from the sidecar
        #: beside the drive on every ask, after the stored answer, so a name changed on disk is
        #: never answered from an older copy. It is not part of `_folder_key`: naming a drive must
        #: not make the app read the drive again.
        "driver": driver.key(folder),
    })


def _with_record(folder: Path, answer: dict[str, Any]) -> dict[str, Any]:
    """A **copy**'s laps answered by the record of its drive (G45, rig 2026-12-03 H1).

    One drive is one native and one SimHub recording, and the native copy is the record
    (`laps.pb.one_copy`). The SimHub window cannot see whether the game accepted a lap and states no
    weather, so the 19:01 folder called lap 5 — the native lap 15 — invalid and its conditions unknown
    while the native recording of that same lap says valid and dry. Answering from the copy's own
    window alone made History and the Report state one physical lap two ways.

    `laps.pb.record_answers` merges the two answers for one lap (type, validity and conditions from the
    record; the time, the coverage and what this recording measured from the copy) and this folds the
    merged rows into `lap_details`, which is what History prints. History's best lap and
    `best_by_condition` are then recomputed from those rows — a lap the record proves valid may be this
    recording's best lap, and the page may not say "best 7:42.616" over a valid 7:40.563 below it.

    Everything else is unchanged: a native folder, a SimHub drive with no native copy on disk, or a
    drive whose two windows could not be paired gets `{}` from `record_answers`, and this returns the
    answer it was given.
    """
    from laps.pb import record_answers                   # lazy: `laps.pb` imports this module

    try:
        record = record_answers(folder, answer, folders=list_session_folders(folder.parent))
    except Exception:                                    # one page never dies for this (D1)
        return answer
    if not record:
        return answer
    rows = [record.get(int(row.get("number") or 0), row) if isinstance(row, dict) else row
            for row in answer.get("lap_details") or []]
    answer = {**answer, "lap_details": rows}
    counted = [row for row in rows
               if row.get("usable") and isinstance(row.get("time_s"), (int, float))]
    answer["best_lap_s"] = min((float(row["time_s"]) for row in counted), default=None)
    by_condition: dict[str, float] = {}
    for row in counted:
        conditions = row.get("conditions") or {}
        label = conditions.get("label", "unknown")
        band = conditions.get("temp_band")
        key = f"{label}/{band}" if band else str(label)
        if key not in by_condition or float(row["time_s"]) < by_condition[key]:
            by_condition[key] = float(row["time_s"])
    answer["best_by_condition"] = by_condition
    # the best lap as the reader states it — the same keys `best_stated_lap().to_dict()` carries, from
    # the row that rule picks (a merged row already *is* one of those dicts)
    best_row = min(counted, key=lambda row: (float(row["time_s"]), int(row.get("number") or 0)),
                   default=None)
    if best_row is not None:
        answer["best_lap"] = {key: best_row.get(key) for key in
                              ("number", "type", "valid", "usable", "comparable", "time_s",
                               "readable", "possible", "whole", "coverage", "why_not", "reason",
                               "validity_text", "impact", "state_text")}
    return answer


def stored_answer(folder: Path) -> dict[str, Any] | None:
    """The stored reader's answer for `folder`, without reading it — `None` if there is none.

    What the start-up sweep asks to decide whether a folder still costs a lean read (G15). It is
    also the honest answer to "has this folder been judged in this install yet?".
    """
    folder = Path(folder)
    return verdict_cache.get(folder, _folder_key(folder))


def forget_stored_answer(folder: Path) -> None:
    """Drop one folder's stored answer — its session or its laps were just changed by the app."""
    verdict_cache.forget_one(Path(folder))


def _folder_key(folder: Path) -> tuple[Any, ...] | None:
    """A folder's identity for the verdict cache: the rule L12 caches on.

    The path, and the size and mtime of the two files the reader opens. A lap delete, a session
    delete or a new lap rewrites one of them, so a record made before it cannot be read back after
    it — the same guarantee `laps.read.classify_folder` gives its own cache.

    **One request asks this once per folder** (`one_walk`): it is two `stat` calls, `laps.pb` asks
    it for every folder of the pool on every corpus it builds, and the rig's History found 379,147
    `stat` calls in one render. Inside a walk the identity is the one the walk read, which is also
    what makes the render self-consistent: a lap deleted by another window mid-render cannot make
    half of History answer for the old folder and half for the new one.
    """
    walk = current_walk()
    if walk is not None:
        key = str(folder)
        if key not in walk.keys:
            walk.keys[key] = _folder_key_on_disk(folder)
        return walk.keys[key]
    return _folder_key_on_disk(folder)


def _folder_key_on_disk(folder: Path) -> tuple[Any, ...] | None:
    """`_folder_key`'s answer as it is on disk, right now."""
    try:
        meta = (folder / SESSION_JSON).stat()
    except OSError:
        return None
    try:
        stream = (folder / RAW_CSV).stat()
        raw_key: tuple[int, int] | None = (stream.st_size, stream.st_mtime_ns)
    except OSError:
        raw_key = None
    return (str(folder), meta.st_size, meta.st_mtime_ns, raw_key)


def _reader_answer(folder: Path, laps_payload: list[dict[str, Any]], length: float, *,
                   best_stated_lap, impossible_lap_time) -> dict[str, Any]:
    """The reader's answer for one folder: the stored one if it is still true, else a fresh read.

    **A page never waits for this** (v0.3.32). Inside `stored_only`, the order is: this build's
    stored answer; the previous rules' stored answer, with `updating: True` on it (the row is served
    and marked, exactly as the rig asked); the folder's own claims with `updating: True` when a
    background sweep is live to replace them; and only when **no sweep will** — a test, an export, a
    driver who turned it off — the fresh read v0.3.31 always did.
    """
    key = _folder_key(folder)
    covered = stored_ok()
    state = verdict_cache.get_state(folder, key, allow_stale=covered)
    if state["answer"] is not None:
        if state["fresh"]:
            return state["answer"]
        return {**state["answer"], "updating": True}
    if covered:
        return {**_claims_as_reader_answer(folder), "updating": True}
    answer = _compute_reader_answer(folder, laps_payload, length,
                                   best_stated_lap=best_stated_lap,
                                   impossible_lap_time=impossible_lap_time)
    if answer["lap_source"] == "reader":
        # only a real verdict is worth keeping: a folder with no rows, or one still being written,
        # is answered from its own claims, and that answer changes with every flush
        verdict_cache.put(folder, key, answer)
    return answer


def _claims_as_reader_answer(folder: Path) -> dict[str, Any]:
    """`session.json`'s claims in the shape `_reader_answer` answers with — what a page shows at once.

    `_summary_from_claims` already builds the rows a build without `/laps` prints; this keeps the six
    keys the reader contributes and nothing else, so `summary` folds it into one answer exactly as it
    folds a stored one. `lap_source` says `"session.json"` — the weaker source is **named**, never
    passed off as a verdict (§13 D2) — and `updating` says the sweep is on its way.
    """
    claims = _summary_from_claims(Path(folder))
    return {key: claims.get(key) for key in
            ("lap_details", "best_lap_s", "best_lap", "best_by_condition", "lap_source",
             "best_source")}


def _compute_reader_answer(folder: Path, laps_payload: list[dict[str, Any]], length: float, *,
                           best_stated_lap, impossible_lap_time) -> dict[str, Any]:
    """Read the folder and state every lap: `lap_details`, the best lap, and where each came from."""
    from laps.authority import lap_answers

    verdicts, spans, length, lap_source, reader = _reader_claims(folder, length)
    # G16a: the one answer per lap, from the one function (`laps.authority.lap_answers`) — type,
    # validity, the reason key and the validity sentence the Report prints as well. History does not
    # apply a second rule on top, which is how the two pages came to name one lap two ways.
    answers = lap_answers(folder, verdicts=reader, read=reader is not None, length=length,
                          entries=laps_payload)
    details: list[dict[str, Any]] = []
    for entry in laps_payload:
        number = int(entry.get("number") or 0)
        row = answers[number].to_dict()
        row["conditions"] = entry.get("conditions") or {}
        details.append(row)

    candidates = [{"time_s": float(row["time_s"]), "conditions": row.get("conditions") or {}}
                  for row in details
                  if row["usable"] and isinstance(row.get("time_s"), (int, float))]
    best_source = "reader"
    if not candidates:
        # No lap this folder can *show* is usable: either it has no rows at all (a folder whose lap
        # files were deleted, or a build without /laps) or every lap is a fragment. The recorded
        # claim is then the only answer there is, and it is named as the weaker source instead of
        # being passed off as a verdict. The two rules that go with it: the physical floor (a time
        # below `plausible_lap_floor_s` is not a whole lap) and — only when no length is known —
        # "a timed lap under half the longest is a fragment" (the 2026-11-29 folder types its 25.3 s,
        # 836 m in-lap `timed, valid` and carries `track_length_m: 0.0`).
        # LOCAL FIX L18 (rig 2026-12-01): a lap the reader has *measured* as not a whole lap (its rows
        # cover under `complete_fraction` of the track) or as a time no whole lap could have, may not
        # come back through the recorded claim. The 15:47 Nordschleife drive's lap 4 crashed at
        # 22.5 km of 25.4 km and the game sent the car to the pits; AMS2 still called it `timed,
        # valid`, so History printed "best 7:17.578" and a "new best" badge while the Report typed it
        # `in` ("the rows cover 89 % of the lap"). Laps the reader could not measure keep the old rule.
        measured_not_whole = {int(row.get("number") or 0) for row in details
                              if row.get("whole") is False or row.get("possible") is False}
        candidates = [{"time_s": float(lap["time_s"]), "conditions": lap.get("conditions") or {}}
                      for lap in laps_payload
                      if lap.get("type") == "timed" and lap.get("valid")
                      and lap.get("reason") is None
                      and int(lap.get("number") or 0) not in measured_not_whole
                      and isinstance(lap.get("time_s"), (int, float))
                      and impossible_lap_time(lap.get("time_s"), length) is None]
        times = [row["time_s"] for row in candidates]
        if len(times) > 1 and max(times) > 0:
            times = [time for time in times if time >= 0.5 * max(times)] or times
            candidates = [row for row in candidates if row["time_s"] in times] or candidates
        if candidates:
            best_source = "session.json"

    by_condition: dict[str, float] = {}
    for row in candidates:
        conditions = row.get("conditions") or {}
        label = conditions.get("label", "unknown")
        band = conditions.get("temp_band")
        key = f"{label}/{band}" if band else str(label)
        best = by_condition.get(key)
        if best is None or float(row["time_s"]) < best:
            by_condition[key] = float(row["time_s"])
    times = [row["time_s"] for row in candidates]
    best = best_stated_lap(laps_payload,
                           verdicts=verdicts,
                           track_length_m=length,
                           spans=spans) if verdicts is not None else None
    return {
        "best_lap_s": min(times) if times else None,
        #: the best lap as the reader states it: which lap it was, and why the others are not —
        #: the page can print "best lap 10" without looking for the smallest number twice
        "best_lap": None if best is None else best.to_dict(),
        "best_by_condition": by_condition,
        #: "reader" = the fastest lap the analysis itself would open; "session.json" = the folder's
        #: own claim because no lap could be shown (no rows on disk)
        "best_source": best_source,
        "lap_details": details,
        #: "reader" = the folder reader's type/validity (the same module the Report uses);
        #: "session.json" = the folder's own claim, the only one available here (still recording,
        #: or a build without /laps)
        "lap_source": lap_source,
    }


def _summary_from_claims(folder: Path) -> dict[str, Any]:
    """The summary a build without `/laps` can still give: `session.json`'s own claims.

    The same shape as `summary()`, with `lap_source`/`best_source` saying `"session.json"` and no
    `best_lap` — because nothing here read a lap. A weaker answer that is *named* as weaker (§13 D2)
    beats a History page that raises, which is what an import of a module the build does not carry
    would otherwise do.
    """
    payload = read_json(folder / SESSION_JSON)
    laps_payload = [lap for lap in (payload.get("laps") or []) if isinstance(lap, dict)]
    timed = [lap for lap in laps_payload
             if lap.get("type") == "timed" and lap.get("valid") and lap.get("reason") is None
             and isinstance(lap.get("time_s"), (int, float))]
    times = [lap["time_s"] for lap in timed]
    if len(times) > 1 and max(times) > 0:
        times = [time for time in times if time >= 0.5 * max(times)] or times
        timed = [lap for lap in timed if lap.get("time_s") in times] or timed
    by_condition: dict[str, float] = {}
    for lap in timed:
        conditions = lap.get("conditions") or {}
        label = conditions.get("label", "unknown")
        band = conditions.get("temp_band")
        key = f"{label}/{band}" if band else str(label)
        best = by_condition.get(key)
        if best is None or float(lap["time_s"]) < best:
            by_condition[key] = float(lap["time_s"])
    return {
        "session_id": Path(folder).name,
        "game": payload.get("game"), "track": payload.get("track"),
        "layout": payload.get("layout"), "car": payload.get("car"),
        "car_class": payload.get("car_class"), "date_utc": payload.get("date_utc"),
        "source": payload.get("source"), "track_length_m": payload.get("track_length_m"),
        "laps": len(laps_payload),
        "best_lap_s": min(times) if times else None,
        "best_lap": None,
        "best_by_condition": by_condition,
        "conditions": sorted({(lap.get("conditions") or {}).get("label")
                              for lap in laps_payload} - {None}),
        "lap_clock": lap_clock(Path(folder), laps_payload),
        "best_source": "session.json",
        "lap_details": [{"number": lap.get("number"), "type": lap.get("type"),
                         "valid": bool(lap.get("valid")), "usable": False, "comparable": False,
                         "time_s": lap.get("time_s"), "readable": False, "possible": True,
                         "whole": True, "coverage": None,
                         "why_not": "no reader in this build: the recorded verdict is reported and "
                                    "nothing is compared",
                         "reason": lap.get("reason"),
                         # G16a wants the same two keys on every row, even this weak one; spelled
                         # here because the module that owns the rule is the one that is missing.
                         "validity_text": ("valid" if lap.get("valid") else
                                           ("invalid – " + str(lap["reason"]).replace("_", " ")
                                            if lap.get("reason") else "invalid")),
                         "conditions": lap.get("conditions") or {}}
                        for lap in laps_payload],
        "lap_source": "session.json",
        "driver": driver.key(folder),
    }


def _reader_claims(folder: Path, length: float) -> tuple[dict[int, Any], dict[int, float],
                                                        float, str, Any]:
    """The folder reader's verdict per **recorded** lap number, and the spans it measured.

    `laps.read.classify_folder(lean=True)` is asked because History summarises *every* session on a
    page: a lean read of the four real recordings is 0.25 s to 2.3 s per folder (the full one 0.5 s
    to 7.9 s), and it is cached on the folder's identity — a finished folder never changes.

    A folder that is still being recorded, or a build without `/laps`, returns no verdicts and the
    recorded claim stands alone; `"session.json"` says so. A reader that raises is the same case: a
    History line must never cost the whole page (rig D1).
    """
    if (folder / "session.inprogress").exists():
        return {}, {}, length, "session.json", None
    try:
        from laps.read import classify_folder, stored_verdicts
        # **A stored verdict is the answer, and asking for it is not a computation** (v0.3.33, A2).
        # The rig's specification: the answer is made when the lap's data is read once (the sweep), and a page
        # reads it. So this asks the drive's own container first, and `classify_folder` — which reads
        # `raw.csv.gz`, splits it and classifies every lap — only runs when no stored verdict answers
        # for this drive at all. Measured on the 37-drive pool: `.cache/verdicts` gone, facts
        # containers present, a fresh process renders History in 0.18 s where this line ran
        # `classify_folder` for 58.33 s (`harness/cold.py`).
        result = stored_verdicts(folder)
        if result is None:
            result = classify_folder(folder, lean=True)
    except Exception:                      # no /laps in the build, or a folder mid-write
        return {}, {}, length, "session.json", None
    by_recorded: dict[int, Any] = {}
    for verdict in result.verdicts:
        by_recorded.setdefault(result.recorded_number(verdict.number), verdict)
    # "the reader" only counts when it read something: a folder with no rows on disk gets the
    # recorded claim back from it, and calling that a verdict would overstate it
    source = "reader" if any(v.readable for v in result.verdicts) else "session.json"
    return by_recorded, dict(result.spans), result.observed_length_m or length, source, result
