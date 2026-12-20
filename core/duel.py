"""Duels by file: one lap in one file you choose to send, compared on the other PC.

A duel is one lap in one self-contained file the driver chooses to share: on the other PC, Sim
Coach opens it and shows on one page how that lap compares with the other driver's own laps of the
same car, track and layout — the gap, and where the time differs when the file carries the trace.

**What a duel is, and what it is not.** A duel is a plain zip archive holding a small description
(the sender's name if they chose one, car, track, layout, lap time, date, conditions, an optional
deadline date and an explicit note that the file can be edited) and, when the sender ticked the box,
the lap's own trace columns in the app's lap-file text format. There is **no server**: the file
travels by message, stick or shared folder, and nobody can enforce a deadline written in it. The
trace's SHA-256 checksum notices a damaged or half-written file; **a checksum is not a signature** —
anyone can edit the file and write a new checksum, so the numbers in it are the sender's word.

**What happens on import.** The file is checked before anything is kept: it must be a zip of this
format, the description must name a car, track and layout and a positive lap time, a deadline must
be a real date, the trace must match its checksum and its own clock must agree with the lap time the
file states. Every refusal is a sentence and leaves nothing behind. A file that passes is kept
byte for byte under `<state root>/duels/<id>.duel.zip` (the id is the first 16 hex digits of the
file's SHA-256, so importing the same file twice gives the same duel), and its trace is unpacked
into `<state root>/.cache/duels/<id>/` as a tiny finished session folder (a `session.json` and
`laps/lap_001.csv`) so the app's own readers — `analysis.timeloss` and `analysis.charts` — read it
exactly as they read a drive. Nothing is written into `sessions/`, and the duel's driver never
enters the owner's bests: the comparison pool is the owner's own drives (`core.driver.key` is
`""`), through `laps.pb.qualifying` and the native-copy-kept fold (`laps.pb.one_copy`).

**Where it lives.** The duel pages are `/duels` (list and import), `/duels/<id>` (the comparison)
and `/session/<id>/duel` (pick a lap of a drive and download its duel file). The feature can be
switched off in `<state root>/duel-settings.json` (`{"v": 1, "enabled": true}`); while it is off,
nothing is imported, exported or compared and the pages say so. Every page is plain server-rendered
HTML with forms and links only — no script of its own, no external asset, no network.
"""

from __future__ import annotations

import contextlib
import csv
import hashlib
import html
import io
import json
import math
import re
import shutil
import uuid
import zipfile
import zlib
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence
from urllib.parse import quote

from core import state

#: The format tag written into a duel's description and required when one is read.
FORMAT = "sim-coach-duel/1"

#: The settings file in the app's state root: the feature's switch. Not a cache.
SETTINGS_FILE = "duel-settings.json"
SETTINGS_VERSION = 1

#: `<state root>/duels/<id>.duel.zip`: the duel files the driver imported, byte for byte.
DUELS_DIR = "duels"
#: `<state root>/.cache/duels/<id>/`: a duel's trace unpacked for the app's own readers.
CACHE_NAME = "duels"

MANIFEST_NAME = "duel.json"
TRACE_NAME = "lap.csv"

#: Bounds: a duel is one lap, never a drive. The 25 km Nordschleife lap is about 0.9 MB zipped with
#: its trace; 64 MB leaves room for a very long track and a very high sample rate.
MAX_DUEL_BYTES = 64 * 1024 * 1024
MAX_TRACE_BYTES = 24 * 1024 * 1024
#: A 25 km lap is about 17,000 rows; this is more than an hour of driving.
MAX_TRACE_ROWS = 400_000
#: A duel file holds its description and at most one lap: more entries than this is another zip.
MAX_ENTRIES = 8
MAX_MANIFEST_BYTES = 256 * 1024
#: The trace's own clock against the lap time the file states: the real drives measured here agree
#: to 0.034 s at worst (a 25 km lap, 448.277 s stated against 448.242 s in the rows), so half a
#: second — or half a percent on a long lap — is a generous door that still refuses a doctored time.
TRACE_TIME_TOLERANCE_S = 0.5
TRACE_TIME_TOLERANCE_SHARE = 0.005

#: How many of the driver's laps and corners a page lists before it says how many are left out.
MAX_LISTED_LAPS = 12
MAX_LISTED_CORNERS = 6

#: A duel id is the first 16 hex digits of its file's SHA-256: safe as a folder and URL component.
_ID = re.compile(r"[0-9a-f]{16}")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")


class DuelError(ValueError):
    """A duel file or request that cannot be used, with the sentence the driver reads."""

    def __init__(self, sentence: str, *, status: int = 400):
        super().__init__(sentence)
        self.status = int(status)


# ============================================================================================
# 1. Small text helpers
# ============================================================================================
def _esc(value: object) -> str:
    return html.escape(str(value if value is not None else ""), quote=True)


def clock(seconds: float | None) -> str:
    """`7:28.277`: minutes and seconds to the millisecond, the app's own lap-clock spelling."""
    if seconds is None:
        return "—"
    minutes, rest = divmod(float(seconds), 60.0)
    return f"{int(minutes)}:{rest:06.3f}"


def _moment(value: object) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None


def date_label(value: object) -> str:
    """`12 Dec 2026 03:50` from an ISO timestamp; the text itself when it cannot be read."""
    moment = _moment(value)
    if moment is None:
        return str(value or "date unknown")
    return f"{moment.day} {moment:%b %Y %H:%M}"


def day_label(value: str) -> str:
    """`31 Dec 2026` from `YYYY-MM-DD`; the text itself when it cannot be read."""
    try:
        parsed = date.fromisoformat(str(value))
    except ValueError:
        return str(value)
    return f"{parsed.day} {parsed:%b %Y}"


def conditions_text(conditions: Mapping[str, Any] | None) -> str:
    """What a page prints for one lap's weather: `dry (cold)`, `dry`, or `conditions unknown`."""
    conditions = conditions or {}
    label = str(conditions.get("label") or "").strip()
    if not label or label == "unknown":
        return "conditions unknown"
    band = str(conditions.get("temp_band") or "").strip()
    return f"{label} ({band})" if band and band != "unknown" else label


def _size_label(size: int | float | None) -> str:
    value = float(size or 0)
    if value < 1024:
        return f"{int(value)} B"
    if value < 1024 * 1024:
        return f"{value / 1024:.0f} kB"
    return f"{value / (1024 * 1024):.1f} MB"


def _finite(value: object) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


# ============================================================================================
# 2. The switch: `<state root>/duel-settings.json`
# ============================================================================================
def settings_path() -> Path:
    """Where the feature's switch lives: `<state root>/duel-settings.json`."""
    return Path(state.state_root()) / SETTINGS_FILE


def read_settings(path: str | Path | None = None) -> dict[str, Any]:
    """`{"enabled": bool, "problem": sentence | None}` — never raises, never silent about damage.

    A missing file is the default (on), as the app's other switches are. A file that is there but
    cannot be read, or is another version, may say "off": the feature waits, and `problem` says why.
    """
    target = Path(path) if path is not None else settings_path()
    from core.session import read_json

    try:
        payload = read_json(target)
    except FileNotFoundError:
        return {"enabled": True, "problem": None}
    except OSError as exc:
        return {"enabled": False,
                "problem": f"the duel settings file could not be read ({type(exc).__name__})"}
    except (ValueError, RecursionError):
        return {"enabled": False, "problem": "the duel settings file is damaged (it is not JSON)"}
    if not isinstance(payload, Mapping):
        return {"enabled": False, "problem": "the duel settings file is not a JSON object"}
    if payload.get("v") != SETTINGS_VERSION:
        return {"enabled": False,
                "problem": (f"the duel settings file is version {payload.get('v')!r}; this build "
                            f"reads version {SETTINGS_VERSION}")}
    raw = payload.get("enabled", True)
    if isinstance(raw, str):
        enabled = raw.strip().lower() in ("1", "true", "yes", "on")
    else:
        enabled = bool(raw)
    return {"enabled": enabled, "problem": None}


def write_settings(enabled: bool, path: str | Path | None = None) -> dict[str, Any]:
    """Save the switch whole or not at all; returns the saved settings."""
    target = Path(path) if path is not None else settings_path()
    from core.session import write_json_atomic

    try:
        write_json_atomic(target, {"v": SETTINGS_VERSION, "enabled": bool(enabled)})
    except OSError:
        for left in target.parent.glob(f"{target.name}.*.tmp"):
            try:
                left.unlink()
            except OSError:
                pass
        raise
    return {"enabled": bool(enabled), "problem": None}


def enabled(path: str | Path | None = None) -> bool:
    """Is the feature switched on? A missing settings file is on."""
    return bool(read_settings(path).get("enabled"))


# ============================================================================================
# 3. The manifest: what a duel file states
# ============================================================================================
_MANIFEST_NOTE = (
    "A duel by file from Sim Coach. This file can be edited: nothing in it is signed or locked. "
    "The checksum of the trace only shows that the trace arrived as sent — anyone can change the "
    "file and write a new checksum. A deadline in this file is a date nobody enforces, because "
    "there is no server."
)


def _printable(text: str) -> bool:
    """No control characters, and nothing a page could not be sent with (a lone surrogate)."""
    return not any(ord(char) < 32 or 0xD800 <= ord(char) <= 0xDFFF for char in text)


def _clean_text(value: object, what: str, *, limit: int = 200, required: bool = True) -> str:
    if value is None:
        if required:
            raise DuelError(f"the duel file names no {what}, so there is nothing to compare; "
                            "nothing was imported")
        return ""
    if not isinstance(value, str):
        raise DuelError(f"the duel file's {what} is not text, so the file cannot be read; nothing "
                        "was imported")
    text = " ".join(value.split())
    if not text:
        if required:
            raise DuelError(f"the duel file names no {what}, so there is nothing to compare; "
                            "nothing was imported")
        return ""
    if len(text) > limit:
        raise DuelError(f"the duel file's {what} is longer than {limit} characters, so it cannot "
                        "be read; nothing was imported")
    if not _printable(text):
        raise DuelError(f"the duel file's {what} carries control characters, so it cannot be "
                        "read; nothing was imported")
    return text


def _clean_conditions(value: object) -> dict[str, Any]:
    """A lap's weather as plain JSON values, bounded; anything else is left out, never guessed."""
    if not isinstance(value, Mapping):
        return {}
    out: dict[str, Any] = {}
    for key, item in list(value.items())[:32]:
        name = str(key)[:40]
        if not _printable(name) or (isinstance(item, str) and not _printable(item)):
            continue
        if isinstance(item, (str, bool)) or item is None:
            out[name] = item if item is None or isinstance(item, bool) else str(item)[:80]
        elif isinstance(item, (int, float)) and _finite(item) is not None:
            out[name] = item
    return out


def clean_manifest(payload: object, *, require_format: bool = True) -> dict[str, Any]:
    """Validate one duel description and return it cleaned, or raise `DuelError` with a sentence."""
    if not isinstance(payload, Mapping):
        raise DuelError("the duel file's description is not a JSON object, so the file cannot be "
                        "read; nothing was imported")
    if require_format and payload.get("format") != FORMAT:
        found = payload.get("format")
        if found is None:
            raise DuelError("this file has no duel format tag, so Sim Coach cannot read it; "
                            "nothing was imported")
        raise DuelError(f"this is a duel file of format {str(found)[:60]!r}; this build reads "
                        f"{FORMAT}; nothing was imported")
    car = _clean_text(payload.get("car"), "car", limit=120)
    track = _clean_text(payload.get("track"), "track", limit=120)
    layout = _clean_text(payload.get("layout"), "layout", limit=120, required=False)
    game = _clean_text(payload.get("game"), "game", limit=80, required=False)
    lap = payload.get("lap")
    if not isinstance(lap, Mapping):
        raise DuelError("the duel file states no lap, so there is nothing to compare; nothing was "
                        "imported")
    number = lap.get("number")
    if isinstance(number, bool) or not isinstance(number, int) or number < 1:
        raise DuelError("the duel file's lap number is not a whole number of 1 or more; nothing "
                        "was imported")
    time_s = _finite(lap.get("time_s"))
    if time_s is None or time_s <= 0:
        raise DuelError("the duel file's lap time is not a positive number of seconds; nothing "
                        "was imported")
    date_utc = _clean_text(lap.get("date_utc"), "lap date", limit=64, required=False)
    ended_utc = _clean_text(lap.get("ended_utc"), "lap end date", limit=64, required=False)
    source = _clean_text(lap.get("source"), "lap source", limit=80, required=False)
    length = _finite(lap.get("track_length_m"))
    if length is not None and length < 0:
        length = None
    sender = payload.get("from") if isinstance(payload.get("from"), Mapping) else {}
    name = _clean_text(sender.get("name"), "driver name", limit=200, required=False)
    from core import driver as core_driver

    name = core_driver.clean(name)
    why = core_driver.problem(name)
    if why is not None:
        raise DuelError(f"the duel file's driver name cannot be kept: {why}; nothing was imported")
    deadline = _clean_text(payload.get("deadline"), "deadline", limit=32, required=False)
    if deadline:
        if not _DATE.match(deadline):
            raise DuelError("the duel file's deadline is not a date written as YYYY-MM-DD; "
                            "nothing was imported")
        try:
            date.fromisoformat(deadline)
        except ValueError as exc:
            raise DuelError("the duel file's deadline is not a real date; nothing was imported") \
                from exc
    created = _clean_text(payload.get("created_utc"), "creation date", limit=64, required=False)
    trace_raw = payload.get("trace")
    trace: dict[str, Any] | None = None
    if trace_raw is not None:
        if not isinstance(trace_raw, Mapping):
            raise DuelError("the duel file's trace description is not a table; nothing was "
                            "imported")
        file_name = trace_raw.get("file")
        if file_name != TRACE_NAME:
            raise DuelError("the duel file's trace is not named the way Sim Coach writes it; "
                            "nothing was imported")
        digest = str(trace_raw.get("sha256") or "").strip().lower()
        if not _SHA256.match(digest):
            raise DuelError("the duel file's trace carries no SHA-256 checksum, so Sim Coach "
                            "cannot tell whether it arrived whole; nothing was imported")
        size = trace_raw.get("bytes")
        rows = trace_raw.get("rows")
        if isinstance(size, bool) or not isinstance(size, int) or size <= 0 \
                or size > MAX_TRACE_BYTES:
            raise DuelError("the duel file's trace size is not a whole number within the limit; "
                            "nothing was imported")
        if isinstance(rows, bool) or not isinstance(rows, int) or not 2 <= rows <= MAX_TRACE_ROWS:
            raise DuelError("the duel file's trace row count is not a whole number within the limit; "
                            "nothing was imported")
        columns_raw = trace_raw.get("columns")
        columns: list[str] = []
        if isinstance(columns_raw, Sequence) and not isinstance(columns_raw, (str, bytes)):
            columns = [str(item)[:40] for item in list(columns_raw)[:64] if isinstance(item, str)]
        trace = {"file": TRACE_NAME, "sha256": digest, "bytes": int(size), "rows": int(rows),
                 "columns": columns}
    return {
        "format": FORMAT,
        "created_utc": created,
        "note": _MANIFEST_NOTE,
        "from": {"name": name},
        "car": car, "track": track, "layout": layout, "game": game,
        "lap": {
            "number": int(number),
            "time_s": float(time_s),
            "date_utc": date_utc,
            "ended_utc": ended_utc,
            "conditions": _clean_conditions(lap.get("conditions")),
            "source": source,
            "track_length_m": None if length is None else float(length),
        },
        "deadline": deadline,
        "trace": trace,
    }


# ============================================================================================
# 4. Export: one lap from this PC as one self-contained file
# ============================================================================================
def _drive_identity(report: Mapping[str, Any] | None) -> tuple[str, str, str]:
    from laps import pb as pb_mod

    return pb_mod.identity(dict(report or {}))


def _qualifying_laps(folder: str | Path) -> list[dict[str, Any]]:
    """This drive's whole, valid, timed laps (`laps.pb.qualifying`), fastest first."""
    from core import session as core_session
    from laps import pb as pb_mod

    answer = core_session.summary(Path(folder))
    rows = pb_mod.qualifying(answer)
    return sorted(rows, key=lambda row: (float(row.get("time_s") or 0.0),
                                         int(row.get("number") or 0)))


def _lap_moment(folder: Path, number: int) -> str:
    """The lap's own end time when the drive states it, else empty."""
    try:
        payload = json.loads((folder / "session.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return ""
    for row in payload.get("laps") or []:
        if isinstance(row, dict) and int(row.get("number") or 0) == int(number):
            return str(row.get("ended_utc") or "")
    return ""


def trace_csv(folder: str | Path, lap: int) -> tuple[bytes, int, list[str]]:
    """The lap's own trace columns as CSV text bytes, row count and column names, through the app's readers.

    Only the columns `analysis.timeloss` reads are written (`TRACE_COLUMNS`), in the app's own lap
    CSV format (`core.csvio.format_value`, six decimals), so the other PC reads the trace with the
    same reader it reads a drive with — no second format and no second set of numbers. A column an
    older recording does not carry is left out; the reader treats a missing column as no value,
    never as a zero.
    """
    from analysis import timeloss
    from core.csvio import format_value
    from laps import columns as lap_columns

    path = lap_columns.lap_file_of(Path(folder) / "laps" / f"lap_{int(lap):03d}.csv")
    if not path.is_file():
        raise DuelError(f"lap {int(lap)} has no lap file in this drive, so the duel cannot carry "
                        "its trace; nothing was made", status=409)
    try:
        stored = timeloss.columns_of_lap(path, timeloss.TRACE_COLUMNS)
        if stored is not None:
            columns, rows = stored
            names = [name for name in timeloss.TRACE_COLUMNS
                     if len(columns.get(name) or []) == rows and rows > 0]
            values = {name: list(columns[name]) for name in names}
        else:
            header, records = timeloss.read_trace_csv(path)
            rows = len(records)
            names = [name for name in timeloss.TRACE_COLUMNS if name in header]
            values = {name: [record.get(name) for record in records] for name in names}
    except Exception as exc:                 # a damaged lap record is a sentence, never a 500
        raise DuelError(f"lap {int(lap)} could not be read for its trace ({type(exc).__name__}); "
                        "nothing was made", status=409) from exc
    if rows < 2 or "t_s" not in names or "lap_dist_m" not in names:
        raise DuelError(f"lap {int(lap)} has no time or distance rows, so the duel cannot carry "
                        "its trace; nothing was made", status=409)
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer)
    writer.writerow(names)
    for index in range(rows):
        writer.writerow([format_value(name, values[name][index]) for name in names])
    data = buffer.getvalue().encode("utf-8")
    return data, rows, names


def _safe_stem(value: object) -> str:
    text = re.sub(r"[^A-Za-z0-9]+", "-", str(value or "")).strip("-").lower()
    return text[:48].strip("-") or "track"


def _zip_bytes(entries: Sequence[tuple[str, bytes]]) -> bytes:
    """A zip with fixed member times and attributes, so the same inputs make the same bytes."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zipped:
        for name, blob in entries:
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = 0o644 << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            zipped.writestr(info, blob)
    return buffer.getvalue()


def _clock_tolerance(stated_s: float) -> float:
    return max(TRACE_TIME_TOLERANCE_S, TRACE_TIME_TOLERANCE_SHARE * float(stated_s))


def _trace_clock(folder: Path, lap: int) -> float | None:
    """How long a lap's own rows run, pauses taken out; None when there is nothing to read."""
    try:
        trace = _trace_of(folder, lap)
    except Exception:
        return None
    return float(trace.driven_s) if trace is not None and trace.driven_s > 0 else None


def build_duel(folder: str | Path, lap: int, *, name: str = "", include_trace: bool = True,
               deadline: str = "", now: datetime | None = None,
               summary: Mapping[str, Any] | None = None) -> tuple[bytes, str, dict[str, Any]]:
    """One lap of this drive as a duel file: `(zip bytes, download filename, manifest)`.

    Nothing is written anywhere. Raises `DuelError` with a sentence when the lap is not a whole,
    valid timed lap of the drive, the name is too long, the deadline is not a real date, or the
    trace cannot be read.
    """
    from core import driver as core_driver
    from core import session as core_session
    from laps import pb as pb_mod

    folder = Path(folder)
    answer = dict(summary) if summary is not None else core_session.summary(folder)
    rows = pb_mod.qualifying(answer)
    chosen = next((row for row in rows if int(row.get("number") or 0) == int(lap)), None)
    if chosen is None:
        raise DuelError(f"lap {int(lap)} is not a whole, valid timed lap of this drive, so it "
                        "cannot be sent as a duel; nothing was made", status=409)
    clean_name = core_driver.clean(name)
    why = core_driver.problem(clean_name)
    if why is not None:
        raise DuelError(f"the driver name cannot be kept: {why}; nothing was made")
    deadline_text = str(deadline or "").strip()
    if deadline_text:
        if not _DATE.match(deadline_text):
            raise DuelError("the deadline is not a date written as YYYY-MM-DD; nothing was made")
        try:
            date.fromisoformat(deadline_text)
        except ValueError as exc:
            raise DuelError("the deadline is not a real date; nothing was made") from exc
    identity = _drive_identity(answer)
    if not identity[0] or not identity[1]:
        raise DuelError("this drive does not say which car or track it is, so a duel cannot name "
                        "it; nothing was made", status=409)
    stamp = now or datetime.now(timezone.utc)
    trace_meta: dict[str, Any] | None = None
    trace_data: bytes | None = None
    entries: list[tuple[str, bytes]] = []
    if include_trace:
        trace_data, row_count, columns = trace_csv(folder, int(lap))
        if len(trace_data) > MAX_TRACE_BYTES:
            raise DuelError(f"the lap's trace is larger than {MAX_TRACE_BYTES // (1024 * 1024)} MB, "
                            "too large for a duel file; export it without the trace instead",
                            status=409)
        driven = _trace_clock(folder, int(lap))
        stated = float(chosen.get("time_s") or 0.0)
        if driven is None or abs(driven - stated) > _clock_tolerance(stated):
            raise DuelError(
                f"lap {int(lap)}'s trace runs {driven or 0.0:.3f} s on its own clock and the lap time is "
                f"{stated:.3f} s, so the other Sim Coach would refuse it as not this lap; untick the "
                "trace to send the lap's time alone, or choose another lap", status=409)
        trace_meta = {"file": TRACE_NAME, "sha256": hashlib.sha256(trace_data).hexdigest(),
                      "bytes": len(trace_data), "rows": int(row_count),
                      "columns": list(columns)}
    manifest = clean_manifest({
        "format": FORMAT,
        "created_utc": stamp.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "note": _MANIFEST_NOTE,
        "from": {"name": clean_name},
        "car": identity[0], "track": identity[1], "layout": identity[2],
        "game": str(answer.get("game") or ""),
        "lap": {
            "number": int(lap),
            "time_s": float(chosen.get("time_s")),
            "date_utc": str(answer.get("date_utc") or ""),
            "ended_utc": _lap_moment(folder, int(lap)),
            "conditions": dict(chosen.get("conditions") or {}),
            "source": str(answer.get("source") or ""),
            "track_length_m": answer.get("track_length_m"),
        },
        "deadline": deadline_text,
        "trace": trace_meta,
    })
    manifest_blob = json.dumps(manifest, indent=1, sort_keys=True).encode("utf-8")
    entries.append((MANIFEST_NAME, manifest_blob))
    if trace_meta is not None and trace_data is not None:
        entries.append((TRACE_NAME, trace_data))
    blob = _zip_bytes(entries)
    filename = ("simcoach-duel-"
                f"{_safe_stem(identity[1])}-{_safe_stem(identity[2])}-"
                f"lap-{int(lap)}-{float(chosen.get('time_s') or 0):.3f}.zip")
    return blob, filename, manifest


# ============================================================================================
# 5. Import: check the file, keep it, unpack its trace for the app's readers
# ============================================================================================
def duels_directory() -> Path:
    """`<state root>/duels`: the duel files the driver imported."""
    return Path(state.state_root()) / DUELS_DIR


def cache_directory(duel_id: str) -> Path:
    """`<state root>/.cache/duels/<id>`: a duel's trace unpacked for `analysis.timeloss`."""
    return state.cache_directory(CACHE_NAME) / duel_id


def _duel_path(duel_id: str) -> Path:
    return duels_directory() / f"{duel_id}.duel.zip"


def _valid_id(duel_id: object) -> str:
    text = str(duel_id or "")
    if not _ID.fullmatch(text):
        raise DuelError("there is no duel with that name on this PC; nothing was opened", status=404)
    return text


def _entry_count(data: bytes) -> int:
    """How many entries the archive says it has, read from its end record before any is listed."""
    at = data.rfind(b"PK\x05\x06")
    return int.from_bytes(data[at + 10:at + 12], "little") if at >= 0 else 0


def _read_entry(zipped: zipfile.ZipFile, info: zipfile.ZipInfo, limit: int) -> bytes:
    """At most `limit` + 1 bytes of one entry, whatever size the file claims for it."""
    with zipped.open(info) as handle:
        return handle.read(limit + 1)


def _read_zip_manifest(data: bytes, *, with_trace: bool = True
                       ) -> tuple[dict[str, Any], bytes | None]:
    """Validate the zip in memory: `(cleaned manifest, trace bytes or None)`; refusals are sentences.

    With `with_trace` off the trace is left alone: a list of files needs their descriptions only.
    """
    if not data:
        raise DuelError("the file is empty — pick the duel file again; nothing was imported")
    if len(data) > MAX_DUEL_BYTES:
        raise DuelError(f"the file is larger than {MAX_DUEL_BYTES // (1024 * 1024)} MB, larger "
                        "than any duel file; nothing was imported", status=413)
    if not zipfile.is_zipfile(io.BytesIO(data)):
        raise DuelError("this is not a duel file: a duel file is a zip archive Sim Coach made; "
                        "nothing was imported")
    too_many = ("this zip file is not a duel file: it holds more than a duel's description and its one "
                "lap; nothing was imported")
    if _entry_count(data) > MAX_ENTRIES:
        raise DuelError(too_many)
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zipped:
            listed = zipped.infolist()
            members = {info.filename: info for info in listed}
            for name in members:
                base = name.replace("\\", "/")
                if ".." in base.split("/") or base.startswith("/"):
                    raise DuelError("the duel file carries a path that leaves its own folder, so "
                                    "nothing was imported")
            if MANIFEST_NAME in members and (len(listed) != len(members)
                                             or set(members) - {MANIFEST_NAME, TRACE_NAME}):
                raise DuelError(too_many)
            if any(info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
                   for info in listed):
                raise DuelError("the duel file is packed in a way Sim Coach does not write; nothing "
                                "was imported")
            info = members.get(MANIFEST_NAME)
            if info is None:
                raise DuelError("this zip file is not a duel file: it has no duel description "
                                "inside; nothing was imported")
            if info.flag_bits & 0x1:
                raise DuelError("the duel file is encrypted, so Sim Coach cannot read it; nothing "
                                "was imported")
            if info.file_size > MAX_MANIFEST_BYTES:
                raise DuelError("the duel file's description is larger than any duel description; "
                                "nothing was imported")
            manifest_raw = _read_entry(zipped, info, MAX_MANIFEST_BYTES)
            if len(manifest_raw) > MAX_MANIFEST_BYTES:
                raise DuelError("the duel file's description is larger than any duel description; "
                                "nothing was imported")
            try:
                payload = json.loads(manifest_raw.decode("utf-8-sig"))
            except (UnicodeDecodeError, ValueError, RecursionError) as exc:
                raise DuelError("the duel file's description is damaged (it is not JSON); "
                                "nothing was imported") from exc
            manifest = clean_manifest(payload)
            trace_meta = manifest.get("trace")
            trace_bytes: bytes | None = None
            if trace_meta is not None and with_trace:
                trace_info = members.get(str(trace_meta["file"]))
                if trace_info is None:
                    raise DuelError("the duel file says it carries the lap's trace, but the trace "
                                    "is not inside the file; nothing was imported")
                if trace_info.flag_bits & 0x1:
                    raise DuelError("the duel file's trace is encrypted, so Sim Coach cannot read "
                                    "it; nothing was imported")
                if trace_info.file_size > MAX_TRACE_BYTES:
                    raise DuelError("the duel file's trace is larger than the limit; nothing was "
                                    "imported", status=413)
                trace_bytes = _read_entry(zipped, trace_info, MAX_TRACE_BYTES)
                if len(trace_bytes) > MAX_TRACE_BYTES:
                    raise DuelError("the duel file's trace is larger than the limit; nothing was "
                                    "imported", status=413)
                if len(trace_bytes) != int(trace_meta["bytes"]):
                    raise DuelError(
                        f"the trace in this duel file is {len(trace_bytes):,} bytes but the file "
                        f"states {int(trace_meta['bytes']):,} bytes; the file was cut off or "
                        "changed, so nothing was imported")
                if hashlib.sha256(trace_bytes).hexdigest() != trace_meta["sha256"]:
                    raise DuelError("the trace in this duel file does not match the file's own "
                                    "checksum; the file was changed or damaged on the way, so "
                                    "nothing was imported")
    except (zipfile.BadZipFile, zlib.error, EOFError, OSError, RuntimeError, NotImplementedError) as exc:
        raise DuelError("this is not a duel file: the zip archive is damaged; nothing was "
                        "imported") from exc
    return manifest, trace_bytes


def _unpack_trace(folder: Path, manifest: Mapping[str, Any], trace_bytes: bytes) -> None:
    """Write the duel's trace as a tiny finished session folder under the cache.

    Built beside its place and put there when it is whole: the other window may be reading it.
    """
    from core.session import write_json_atomic

    if (folder / "session.json").is_file() and (folder / "laps" / "lap_001.csv").is_file():
        return                               # the id is the file's own checksum: it is the same trace
    target, folder = folder, folder.with_name(f"{folder.name}.{uuid.uuid4().hex[:8]}.tmp")
    laps = folder / "laps"
    laps.mkdir(parents=True, exist_ok=True)
    lap = manifest["lap"]
    meta = {
        "format_version": 1,
        "game": str(manifest.get("game") or ""),
        "track": str(manifest["track"]),
        "layout": str(manifest["layout"]),
        "car": str(manifest["car"]),
        "car_class": "",
        "date_utc": str(lap.get("date_utc") or manifest.get("created_utc") or ""),
        "source": "duel",
        "sample_hz": 0.0,
        "track_length_m": float(lap.get("track_length_m") or 0.0),
        "laps": [{
            "number": 1,
            "type": "timed",
            "valid": True,
            "time_s": float(lap["time_s"]),
            "conditions": dict(lap.get("conditions") or {}),
        }],
        "warnings": [],
    }
    (laps / "lap_001.csv").write_bytes(trace_bytes)
    write_json_atomic(folder / "session.json", meta)
    try:
        if target.exists():
            shutil.rmtree(target)
        folder.replace(target)
    except OSError:
        if not (target / "session.json").is_file():      # else the other window was quicker
            raise
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def _check_trace(folder: Path, manifest: Mapping[str, Any],
                 trace_bytes: bytes) -> float:
    """Read the unpacked trace through `analysis.timeloss`; return its driven clock in seconds.

    The trace's own clock must agree with the lap time the file states, or the trace is not the lap
    the file names and the import is refused in a sentence.
    """
    from analysis import timeloss

    try:
        _unpack_trace(folder, manifest, trace_bytes)
        chart = timeloss.load_chart_laps(folder, [1])
    except DuelError:
        raise
    except Exception as exc:
        shutil.rmtree(folder, ignore_errors=True)
        raise DuelError(f"the lap trace in this duel file could not be read as a lap "
                        f"({type(exc).__name__}); nothing was imported") from exc
    trace = next((item for item in chart.traces if item.number == 1), None)
    if trace is None or trace.rows < 2 or trace.driven_s <= 0:
        shutil.rmtree(folder, ignore_errors=True)
        raise DuelError("the lap trace in this duel file has no usable rows; nothing was imported")
    stated = float(manifest["lap"]["time_s"])
    driven = float(trace.driven_s)
    if abs(driven - stated) > _clock_tolerance(stated):
        shutil.rmtree(folder, ignore_errors=True)
        raise DuelError(
            f"the trace's own clock runs {driven:.3f} s, but the file states a lap of "
            f"{stated:.3f} s; the trace is not that lap, so nothing was imported")
    return driven


def import_duel(data: bytes, *, now: datetime | None = None) -> dict[str, Any]:
    """Validate one duel file's bytes, keep it under the state root, unpack its trace; return it.

    Raises `DuelError` with a sentence and leaves nothing behind when anything is wrong. Importing
    the same bytes twice is one duel (the id is the file's own SHA-256 prefix).
    """
    settings = read_settings()
    if not settings["enabled"]:
        raise DuelError((f"{settings['problem']}; nothing was imported" if settings["problem"] else
                         "duels by file are switched off; switch them on at Duels by file before "
                         "importing one; nothing was imported"), status=409)
    manifest, trace_bytes = _read_zip_manifest(data)
    duel_id = hashlib.sha256(data).hexdigest()[:16]
    target = _duel_path(duel_id)
    cache = cache_directory(duel_id)
    driven: float | None = None
    if trace_bytes is not None:
        driven = _check_trace(cache, manifest, trace_bytes)
    # keep the file itself, whole or not at all
    tmp: Path | None = None
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        if not (target.is_file() and target.stat().st_size == len(data)
                and hashlib.sha256(target.read_bytes()).hexdigest() == hashlib.sha256(data).hexdigest()):
            tmp = target.with_name(f"{target.name}.{uuid.uuid4().hex[:8]}.tmp")
            tmp.write_bytes(data)
            from core.session import _replace_with_retry

            _replace_with_retry(tmp, target, in_place=False)
    except OSError as exc:
        if tmp is not None:
            with contextlib.suppress(OSError):
                tmp.unlink(missing_ok=True)
        if not target.is_file():
            shutil.rmtree(cache, ignore_errors=True)
        raise DuelError(f"the duel file could not be kept on this PC ({type(exc).__name__}); "
                        "nothing was imported", status=500) from exc
    return {"id": duel_id, "manifest": manifest, "path": target, "bytes": len(data),
            "trace_driven_s": driven,
            "sentence": ("the duel file is ready to compare" if driven is not None else
                         "the duel file is ready to compare (it carries no lap trace)")}


# ============================================================================================
# 6. Imported duels on disk
# ============================================================================================
@dataclass
class StoredDuel:
    """One imported duel file under the state root, read back for a page."""

    id: str
    path: Path
    bytes: int
    manifest: dict[str, Any] | None
    problem: str | None = None
    mtime: float = 0.0

    @property
    def ok(self) -> bool:
        return self.manifest is not None and self.problem is None

    @property
    def sender(self) -> str:
        return str(((self.manifest or {}).get("from") or {}).get("name") or "")


def read_duel(duel_id: str) -> StoredDuel:
    """One imported duel by id; a missing or damaged file is a sentence, never a made-up duel."""
    duel_id = _valid_id(duel_id)
    path = _duel_path(duel_id)
    if not path.is_file():
        raise DuelError("there is no duel with that name on this PC; nothing was opened", status=404)
    try:
        data = path.read_bytes()
    except OSError as exc:
        return StoredDuel(duel_id, path, 0, None,
                          f"the duel file could not be read ({type(exc).__name__})")
    try:
        # the trace was checked when the file was kept, and is checked again when it is unpacked
        manifest, _trace = _read_zip_manifest(data, with_trace=False)
    except DuelError as exc:
        return StoredDuel(duel_id, path, len(data), None, str(exc))
    return StoredDuel(duel_id, path, len(data), manifest)


def list_duels() -> list[StoredDuel]:
    """Every imported duel file on this PC, newest first."""
    folder = duels_directory()
    if not folder.is_dir():
        return []
    found: list[StoredDuel] = []
    for path in folder.glob("*.duel.zip"):
        duel_id = path.name[:-len(".duel.zip")]
        if not _ID.fullmatch(duel_id):
            continue
        try:
            mtime = path.stat().st_mtime
        except OSError:
            mtime = 0.0
        try:
            stored = read_duel(duel_id)
        except DuelError:
            continue
        stored.mtime = mtime
        found.append(stored)
    found.sort(key=lambda item: (item.mtime, item.id), reverse=True)
    return found


def remove_duel(duel_id: str) -> bool:
    """Forget one imported duel file and its unpacked trace. Only its own two paths are touched."""
    duel_id = _valid_id(duel_id)
    path = _duel_path(duel_id)
    cache = cache_directory(duel_id)
    removed = False
    try:
        path.unlink()
        removed = True
    except FileNotFoundError:
        pass
    except OSError as exc:
        raise DuelError("the duel file is held by another program, so it was not removed; close it "
                        "there and try again", status=409) from exc
    shutil.rmtree(cache, ignore_errors=True)
    if cache.exists():
        raise DuelError(("the duel file was forgotten, but its " if removed else "the ") +
                        "unpacked lap is held by another program and is still on this PC; close it "
                        "there, then open the same file again and forget it once more", status=409)
    return removed


# ============================================================================================
# 7. The comparison: the sender's lap against the owner's own laps
# ============================================================================================
@dataclass(frozen=True)
class LocalLap:
    """One whole, valid, timed lap of the owner's on this car, track and layout."""

    folder: Path
    session_id: str
    lap: int
    time_s: float
    date_utc: str
    conditions: dict[str, Any]
    source: str

    @property
    def key(self) -> str:
        return f"{self.session_id}:{self.lap}"

    @property
    def label(self) -> str:
        return f"lap {self.lap} ({clock(self.time_s)})"


@dataclass
class Comparison:
    """Everything the duel page says about one file against this PC's laps, or why it cannot."""

    sender_time_s: float
    laps: list[LocalLap] = field(default_factory=list)
    best: LocalLap | None = None
    against: LocalLap | None = None
    gap_s: float | None = None
    conditions_note: str = ""
    conditions_words: str = ""
    trace_rows: int = 0
    trace_bytes: int = 0
    trace_clock_s: float | None = None
    trace_agreement_s: float | None = None
    curve: Any = None                      # analysis.timeloss.LapComparison when it could be made
    trace_note: str | None = None          # why there is no curve/corner comparison
    capped: int = 0                        # how many owner's laps were left out of the list
    unread: int = 0                        # drives of this car and track still being read
    whose: str = ""                        # the active profile's name; "" is the owner


def owner_laps(identity: tuple[str, str, str], sessions_dir: str | Path,
               driver: str = "", unread: list[str] | None = None) -> list[LocalLap]:
    """The driver's own whole, valid, timed laps of one car, track and layout, fastest first.

    `driver` is the active profile; "" is the owner, whose drives carry no driver name. Another
    driver's drive on this PC never competes, and a duel names its driver without ever joining
    anybody's pool. A drive that is still being read is named in `unread`: its laps may be missing. One drive recorded by two windows counts once, the native copy kept (`laps.pb.one_copy`).
    The pool is read under the caller's `one_walk` when there is one and from stored answers.
    """
    from core import driver as core_driver
    from core import session as core_session
    from laps import pb as pb_mod

    if not all(identity[:2]):
        return []
    pairs: list[tuple[Path, dict[str, Any]]] = []
    for folder in core_session.list_session_folders(Path(sessions_dir)):
        if core_driver.key(folder) != driver:
            continue
        try:
            meta = core_session.read_json(folder / "session.json") or {}
        except (OSError, ValueError):
            continue
        if not isinstance(meta, Mapping):
            continue
        if (str(meta.get("car") or ""), str(meta.get("track") or ""),
                str(meta.get("layout") or "")) != tuple(identity):
            continue
        answer = core_session.summary(folder)
        if unread is not None and (not answer or answer.get("updating")) \
                and not (folder / "session.inprogress").exists():     # the drive being recorded is not late
            unread.append(folder.name)
        if answer:
            pairs.append((folder, answer))
    kept = pb_mod.one_copy(pairs)
    laps: list[LocalLap] = []
    for folder, answer in kept:
        if pb_mod.identity(answer) != tuple(identity):
            continue
        for row in pb_mod.qualifying(answer):
            laps.append(LocalLap(
                folder=Path(folder),
                session_id=str(answer.get("session_id") or folder.name),
                lap=int(row.get("number") or 0),
                time_s=float(row.get("time_s") or 0.0),
                date_utc=str(row.get("ended_utc") or answer.get("date_utc") or ""),
                conditions=dict(row.get("conditions") or {}),
                source=str(answer.get("source") or ""),
            ))
    laps.sort(key=lambda item: (item.time_s, item.session_id, item.lap))
    return laps


def _ensure_trace_folder(stored: StoredDuel) -> Path | None:
    """The duel's unpacked trace folder, rebuilt from its kept file when the cache was cleared."""
    manifest = stored.manifest
    if not manifest or not manifest.get("trace"):
        return None
    folder = cache_directory(stored.id)
    if (folder / "session.json").is_file() and (folder / "laps" / "lap_001.csv").is_file():
        return folder
    try:
        data = stored.path.read_bytes()
        parsed, trace_bytes = _read_zip_manifest(data)
    except (OSError, DuelError):
        return None
    if trace_bytes is None:
        return None
    try:
        _unpack_trace(folder, parsed, trace_bytes)
    except OSError:
        return None
    return folder


def _trace_of(folder: Path, number: int):
    from analysis import timeloss

    chart = timeloss.load_chart_laps(folder, [number])
    return next((trace for trace in chart.traces if trace.number == number), None)


def compare_duel(stored: StoredDuel, sessions_dir: str | Path, *,
                 against_key: str | None = None) -> Comparison:
    """Compare one imported duel with the owner's laps; every failure is a sentence in the result."""
    from analysis import timeloss
    from laps import pb as pb_mod

    manifest = stored.manifest
    if manifest is None:
        raise DuelError(stored.problem or "the duel file cannot be read")
    lap = manifest["lap"]
    sender_time = float(lap["time_s"])
    identity = (manifest["car"], manifest["track"], manifest["layout"])
    result = Comparison(sender_time_s=sender_time)
    from core import profiles

    result.whose, unread = profiles.active_key(), []
    result.laps = owner_laps(identity, sessions_dir, result.whose, unread)
    result.unread = len(unread)
    if result.laps:
        result.best = result.laps[0]
        result.gap_s = round(sender_time - result.best.time_s, 3)
        result.capped = max(0, len(result.laps) - MAX_LISTED_LAPS)
        sender_conditions = dict(lap.get("conditions") or {})
        sender_key = pb_mod.condition_key(sender_conditions)
        local_keys = {pb_mod.condition_key(item.conditions) for item in result.laps}
        note = pb_mod.conditions_sentence(sender_key, local_keys)
        result.conditions_note = note
        if note == pb_mod.DIFFERENT_CONDITIONS:
            here = " / ".join(sorted({conditions_text(item.conditions) for item in result.laps}))
            result.conditions_words = (
                f"The two laps were driven in different conditions (the sender's: "
                f"{conditions_text(sender_conditions)}; yours: {here}), so the gap is not only pace.")
        elif note == pb_mod.CONDITIONS_UNKNOWN:
            result.conditions_words = (
                "One of the two laps does not say what the conditions were, so the gap is not "
                "known to be on the same conditions.")
        wanted = str(against_key or "").strip()
        reference = result.best
        if wanted:
            chosen = next((item for item in result.laps if item.key == wanted), None)
            if chosen is None:
                result.trace_note = ("the lap asked for as the comparison is not one of your whole, "
                                     "valid timed laps of this car, track and layout")
            else:
                reference = chosen
        result.against = reference
    trace_meta = manifest.get("trace")
    if trace_meta is None:
        result.trace_note = ("this duel file carries no lap trace, so there is nothing to measure "
                             "where the time differs; the gap above is the whole comparison")
        return result
    result.trace_rows = int(trace_meta.get("rows") or 0)
    result.trace_bytes = int(trace_meta.get("bytes") or 0)
    folder = _ensure_trace_folder(stored)
    if folder is None:
        result.trace_note = ("the duel's trace could not be unpacked from the kept file, so the "
                             "time-loss comparison cannot be made; import the file again")
        return result
    try:
        sender_trace = _trace_of(folder, 1)
    except Exception as exc:
        result.trace_note = (f"the duel's trace could not be read ({type(exc).__name__}), so the "
                             "time-loss comparison cannot be made")
        return result
    if sender_trace is None:
        result.trace_note = ("the duel's trace holds no usable lap, so the time-loss comparison "
                             "cannot be made")
        return result
    result.trace_clock_s = round(float(sender_trace.driven_s), 3)
    result.trace_agreement_s = round(float(sender_trace.driven_s) - sender_time, 3)
    if result.against is None:
        result.trace_note = ("the file carries a lap trace, but you have no whole, valid timed lap "
                             "of this car, track and layout on this PC to compare it with")
        return result
    if result.trace_note:
        return result
    try:
        local_trace = _trace_of(result.against.folder, result.against.lap)
        if local_trace is None:
            result.trace_note = (f"your {result.against.label}'s trace could not be read, so the "
                                 "time-loss comparison cannot be made")
            return result
        result.curve = timeloss.compare(local_trace, sender_trace)
    except timeloss.EmptyLap as exc:
        result.trace_note = f"the two traces could not be compared: {exc}"
    except Exception as exc:
        result.trace_note = (f"the two traces could not be compared ({type(exc).__name__}); the gap "
                             "above still stands")
    return result


# ============================================================================================
# 8. Pages: plain server-rendered HTML, forms and links only, no script of its own
# ============================================================================================
_CSS = """<style>
.duel { max-width: 56rem; }
.duel p { margin: .45rem 0; }
.duel .duelnote { border: 1px solid var(--border); border-radius: 8px; padding: .55rem .8rem;
                  background: var(--panel); font-size: .84rem; margin: .8rem 0; }
.duel .duelnote p { margin: .3rem 0; }
.duel .duelform { border: 1px solid var(--border); border-radius: 8px; padding: .6rem .8rem;
                  background: var(--panel); margin: .7rem 0; }
.duel .duelform p { margin: .35rem 0; }
.duel input[type=text], .duel input[type=date], .duel select, .duel input[type=file] {
  font: inherit; font-size: .85rem; padding: .18rem .45rem; border: 1px solid var(--border);
  border-radius: 6px; background: var(--input); color: var(--fg); max-width: 100%; }
.duel label { font-size: .85rem; }
.duel .msg.bad { color: var(--bad); }
.duel .msg.good { color: var(--good); }
.duel table.duel { width: 100%; border-collapse: collapse; font-size: .84rem; margin: .5rem 0 .8rem; }
.duel table.duel th, .duel table.duel td { text-align: left; padding: .22rem .45rem;
  border-bottom: 1px solid var(--border2); }
.duel table.duel td.num, .duel table.duel th.num { font-variant-numeric: tabular-nums;
  text-align: right; white-space: nowrap; }
.duel .duelwrap { overflow-x: auto; }
.duel svg.duelchart { width: 100%; height: auto; border: 1px solid var(--border); border-radius: 8px;
  background: var(--panel); display: block; margin: .4rem 0; }
.duel .gap { font-size: 1.05rem; margin: .6rem 0; }
.duel ul.duellist { list-style: none; padding: 0; margin: .5rem 0; }
.duel ul.duellist li { border-bottom: 1px solid var(--border2); padding: .35rem 0; font-size: .9rem; }
.duel .duelsend { font-size: .84rem; }
@media (max-width: 600px) {
  .duel table.duel { font-size: .76rem; }
  .duel table.duel th, .duel table.duel td { padding: .18rem .25rem; }
  .duel .duelform input[type=text], .duel .duelform input[type=date], .duel .duelform select {
    width: 100%; box-sizing: border-box; }
}
</style>"""


def _honesty_block() -> str:
    return (
        "<section class='duelnote' aria-label='What a duel file is and is not'>"
        "<p><b>No server.</b> Sim Coach has no server and no account: a duel is one file you send "
        "to another person by message, stick or shared folder, and their Sim Coach reads it. "
        "Nothing is uploaded from either PC.</p>"
        "<p><b>A deadline is only a date in the file.</b> If the file names a deadline, Sim Coach "
        "shows it to you, but nobody enforces it: there is no server to check when a lap was "
        "driven.</p>"
        "<p><b>The numbers are the sender's word.</b> When the file carries the lap's trace, Sim "
        "Coach checks that the trace arrived whole (its checksum). A checksum is not a signature: "
        "anyone can edit the file and write a new checksum. Treat the lap time, date and trace as "
        "the sender's word.</p>"
        "<p>The file can be opened and edited by anyone, with any zip tool or a text editor.</p>"
        "</section>")


def _switch_form(on: bool) -> str:
    value = "0" if on else "1"
    label = "Switch duels off" if on else "Switch duels on"
    return (
        "<form method='post' action='/api/duels/settings' class='duelform'>"
        f"<input type='hidden' name='enabled' value='{value}'>"
        f"<button type='submit'>{label}</button>"
        "<span class='muted'> Duels by file are "
        + ("switched on. Turning them off keeps the files already on this PC and stops every "
           "import, export and comparison until they are switched on again."
           if on else
           "switched off. Nothing is imported, exported or compared until they are switched on "
           "again.") + "</span></form>")


def _import_form() -> str:
    return (
        "<form method='post' action='/duels/import' enctype='multipart/form-data' class='duelform'>"
        "<p><label for='duelfile'>Duel file</label> "
        "<input id='duelfile' type='file' name='duel' accept='.zip,application/zip' required> "
        "<button type='submit'>Open the duel</button></p>"
        "<p class='muted'>One file, the one the other driver sent you. It stays on this PC; "
        "nothing is uploaded.</p></form>")


def duels_body(*, error: str = "", message: str = "") -> str:
    """The `/duels` page: the switch, the import form and the list of imported duels."""
    settings = read_settings()
    on = bool(settings.get("enabled"))
    parts = [
        _CSS,
        "<div class='duel'>",
        "<p class='muted'><a href='/history'>&larr; History</a></p>",
        "<h2>Duels by file</h2>",
        "<p class='muted'>A duel is one lap in one file you choose to send to another driver. On "
        "the other PC, Sim Coach compares it with that driver's own whole, valid timed laps of the "
        "same car, track and layout: the gap, and where the time differs when the file carries the "
        "lap's trace.</p>",
    ]
    if settings.get("problem"):
        parts.append(f"<p class='msg bad' role='alert'>{_esc(settings['problem'])}</p>")
    if error:
        parts.append("<p class='msg bad' role='alert'>" + _esc(error) + "</p>")
    if message:
        parts.append("<p class='msg good' role='status'>" + _esc(message) + "</p>")
    if not on:
        parts.append("<p><b>Duels by file are switched off.</b></p>")
        parts.append(_switch_form(False))
        parts.append("</div>")
        return "".join(parts)
    parts.append("<h2>Open a duel file</h2>")
    parts.append(_import_form())
    duels = list_duels()
    parts.append("<h2>Duel files on this PC</h2>")
    if not duels:
        parts.append("<p class='muted'>No duel file has been opened on this PC yet.</p>")
    else:
        items: list[str] = []
        for stored in duels:
            if not stored.ok or stored.manifest is None:
                items.append(
                    f"<li><b>a duel file that cannot be read</b> ({_size_label(stored.bytes)}) — "
                    f"<span class='msg bad'>{_esc(stored.problem or 'damaged')}</span> "
                    f"<form method='post' action='/duels/{stored.id}/remove' style='display:inline'>"
                    "<button type='submit'>Forget it</button></form></li>")
                continue
            manifest = stored.manifest
            lap = manifest["lap"]
            sender = stored.sender or "no name in the file"
            deadline = (f" · deadline {day_label(manifest['deadline'])} (not enforced: a date in "
                        "the file)" if manifest.get("deadline") else "")
            trace = " · with trace" if manifest.get("trace") else " · no trace"
            items.append(
                f"<li><a href='/duels/{stored.id}'>{_esc(sender)} · {_esc(manifest['track'])} "
                f"{_esc(manifest['layout'])} · lap {int(lap['number'])} · "
                f"{_esc(clock(float(lap['time_s'])))}</a> — "
                f"{_esc(date_label(lap.get('ended_utc') or lap.get('date_utc')))}"
                f"{_esc(deadline)}{_esc(trace)}</li>")
        parts.append("<ul class='duellist'>" + "".join(items) + "</ul>")
    parts.append(_honesty_block())
    parts.append("<h2>Send a duel</h2>")
    parts.append("<p class='muted duelsend'>Open one of your drives in <a href='/history'>History</a> "
                 "and press <b>Duel by file</b> above its laps. You pick one whole, valid timed lap, "
                 "whether its trace travels with it, a name and an optional deadline, and the "
                 "browser saves the file. Nothing is sent anywhere.</p>")
    parts.append("<h2>The switch</h2>")
    parts.append(_switch_form(True))
    parts.append("</div>")
    return "".join(parts)


def session_link(session_id: str) -> str:
    """The session page's link to the export page, or nothing while duels are switched off."""
    if not enabled():
        return ""
    return ("<p class='muted duellink'><a href='/session/"
            f"{quote(str(session_id), safe='')}/duel'>Duel by file &mdash; send one of these laps "
            "to another driver</a></p>")


def session_duel_body(folder: str | Path, session_id: str, *, report: Mapping[str, Any],
                      error: str = "") -> str:
    """The export page of one drive: pick a whole valid timed lap and download its duel file."""
    from core import driver as core_driver

    folder = Path(folder)
    session = quote(str(session_id), safe="")
    title = f"{report.get('track') or 'this track'} {report.get('layout') or ''}".strip()
    parts = [
        _CSS,
        "<div class='duel'>",
        f"<p class='muted'><a href='/session/{session}'>&larr; back to the drive</a> · "
        "<a href='/history'>History</a> · <a href='/duels'>Duels by file</a></p>",
        f"<h2>Duel by file &mdash; {_esc(title)}</h2>",
        f"<p class='muted'>{_esc(report.get('car') or '')} · drive of "
        f"{_esc(date_label(report.get('date_utc')))}</p>",
    ]
    if error:
        parts.append("<p class='msg bad' role='alert'>" + _esc(error) + "</p>")
    if not enabled():
        parts.append("<p><b>Duels by file are switched off.</b> Switch them on at "
                     "<a href='/duels'>Duels by file</a> to send one of these laps.</p>")
        parts.append("</div>")
        return "".join(parts)
    rows = _qualifying_laps(folder)
    if not rows:
        parts.append("<p>This drive has no whole, valid timed lap to send. A lap the game called "
                     "invalid, an out-lap or an in-lap is not sent as a duel.</p>")
        parts.append("</div>")
        return "".join(parts)
    name, why = core_driver.read(folder)
    if why:
        parts.append("<p class='msg bad'>" + _esc(why) + "</p>")
    options = "".join(
        f"<option value='{int(row['number'])}'>lap {int(row['number'])} — "
        f"{_esc(clock(float(row['time_s'])))}"
        + (f" — {_esc(date_label(row.get('ended_utc') or report.get('date_utc')))}"
           if row.get("ended_utc") else "")
        + "</option>" for row in rows)
    named_note = ("This drive is named " + _esc(name) + "; the file carries that name unless you "
                  "change the box above." if name else
                  "This drive has no driver name, so the file carries a name only if you type one.")
    parts.append(
        "<form method='get' action='/session/" + session + "/duel/download' class='duelform'>"
        "<p><label for='duellap'>lap</label> <select id='duellap' name='lap'>" + options
        + "</select></p>"
        "<p><label for='duelname'>your name (optional)</label> "
        f"<input id='duelname' type='text' name='name' maxlength='60' autocomplete='off' "
        f"value='{_esc(name)}'> <span class='muted'>{named_note}</span></p>"
        "<p><label for='dueldeadline'>deadline (optional)</label> "
        "<input id='dueldeadline' type='date' name='deadline'> "
        "<span class='muted'>a date written in the file; there is no server, so nobody enforces "
        "it</span></p>"
        "<p><label><input type='checkbox' name='trace' value='1' checked> include the lap's trace, "
        "so the other driver can see where the time differs</label></p>"
        "<p><button type='submit'>Export the duel file</button></p></form>")
    parts.append(
        "<p class='muted'>The trace is the lap's own columns from this PC: distance, time, speed, "
        "brake, throttle, clutch, gear, revs, G-forces, steering, positions and the lap's validity "
        "flag. Leave the box unticked to send only the lap's time and facts. The browser saves the "
        "file to your downloads; nothing is written into the drive and nothing is sent anywhere."
        "</p>")
    parts.append(_honesty_block())
    parts.append("</div>")
    return "".join(parts)


def _delta_svg(curve: Any) -> str:
    """The delta curve as inline SVG: the sender's clock minus the reference lap's at each metre."""
    xs = [float(value) for value in curve.distance_m]
    ys = [float(value) for value in curve.delta_s]
    if len(xs) < 2:
        return ""
    # at most ~240 points, keeping the shape (min/max of each bucket)
    buckets = 240
    if len(xs) > buckets:
        step = len(xs) / buckets
        narrow_x: list[float] = []
        narrow_y: list[float] = []
        for index in range(buckets):
            lo = int(index * step)
            hi = max(lo + 1, int((index + 1) * step))
            part = ys[lo:hi]
            pick = lo + (max(range(len(part)), key=lambda k: abs(part[k])) if part else 0)
            narrow_x.append(xs[pick])
            narrow_y.append(ys[pick])
        xs, ys = narrow_x, narrow_y
    width, height = 900.0, 210.0
    left, right, top, bottom = 58.0, 14.0, 12.0, 30.0
    x0, x1 = min(xs), max(xs)
    ymin, ymax = min(0.0, min(ys)), max(0.0, max(ys))
    span = max(ymax - ymin, 0.1)
    ymin -= span * 0.08
    ymax += span * 0.08
    span = ymax - ymin

    def px(value: float) -> float:
        return left + (value - x0) / max(x1 - x0, 1e-9) * (width - left - right)

    def py(value: float) -> float:
        return top + (ymax - value) / span * (height - top - bottom)

    points = " ".join(f"{px(x):.1f},{py(y):.1f}" for x, y in zip(xs, ys))
    zero = py(0.0)
    grid = "".join(
        f"<line x1='{left:.1f}' y1='{py(value):.1f}' x2='{width - right:.1f}' "
        f"y2='{py(value):.1f}' stroke='var(--border)' stroke-width='1'/>"
        for value in (ymin + span * 0.08, ymax - span * 0.08))
    label = (f"Time difference curve: the sender's lap against your lap at the same distance; "
             f"from {x0:,.0f} to {x1:,.0f} metres; at the end {ys[-1]:+.3f} seconds")
    ticks = (
        f"<text x='{left - 6:.1f}' y='{py(ymax - span * 0.08) + 4:.1f}' text-anchor='end' "
        "font-size='11' fill='var(--muted)'>" + f"{ymax - span * 0.08:+.2f} s</text>"
        f"<text x='{left - 6:.1f}' y='{zero + 4:.1f}' text-anchor='end' font-size='11' "
        f"fill='var(--muted)'>0</text>"
        f"<text x='{left - 6:.1f}' y='{py(ymin + span * 0.08) + 4:.1f}' text-anchor='end' "
        "font-size='11' fill='var(--muted)'>" + f"{ymin + span * 0.08:+.2f} s</text>"
        f"<text x='{left:.1f}' y='{height - 8:.1f}' font-size='11' fill='var(--muted)'>"
        f"{x0:,.0f} m</text>"
        f"<text x='{width - right:.1f}' y='{height - 8:.1f}' text-anchor='end' font-size='11' "
        f"fill='var(--muted)'>{x1:,.0f} m</text>")
    return (
        f"<svg class='duelchart' viewBox='0 0 {width:.0f} {height:.0f}' role='img' "
        f"aria-label='{_esc(label)}'>{grid}"
        f"<line x1='{left:.1f}' y1='{zero:.1f}' x2='{width - right:.1f}' y2='{zero:.1f}' "
        "stroke='var(--fg)' stroke-width='1' stroke-dasharray='4 3'/>"
        f"<polyline points='{points}' fill='none' stroke='var(--sel)' stroke-width='2' "
        "stroke-linejoin='round'/>"
        f"{ticks}</svg>")


def _signed(value: float | None, digits: int = 3) -> str:
    if value is None:
        return "—"
    return f"{float(value):+.{digits}f}"


def _duel_facts_table(stored: StoredDuel) -> str:
    manifest = stored.manifest or {}
    lap = manifest.get("lap") or {}
    sender = stored.sender or "no name in the file"
    moment = lap.get("ended_utc") or lap.get("date_utc")
    rows = [
        ("From", sender),
        ("Car", str(manifest.get("car") or "")),
        ("Track", f"{manifest.get('track') or ''} {manifest.get('layout') or ''}".strip()),
        ("Lap", f"{int(lap.get('number') or 0)} — {clock(float(lap.get('time_s') or 0.0))}"),
        ("Driven", date_label(moment) if moment else "date not stated"),
        ("Conditions", conditions_text(lap.get("conditions"))),
        ("Trace", (f"{int((manifest.get('trace') or {}).get('rows') or 0):,} rows, "
                   f"{_size_label((manifest.get('trace') or {}).get('bytes'))}"
                   if manifest.get("trace") else "none in the file")),
        ("File", (f"{_size_label(stored.bytes)}; the trace matches its checksum"
                  if manifest.get("trace") else
                  f"{_size_label(stored.bytes)}; no checksum (there is no trace to check)")),
    ]
    cells = "".join(
        f"<tr><th scope='row'>{_esc(name)}</th><td>{_esc(value)}</td></tr>" for name, value in rows)
    return ("<div class='duelwrap'><table class='duel'><caption class='muted'>"
            "The sender's lap, as the file states it</caption><tbody>" + cells
            + "</tbody></table></div>")


def duel_page_body(stored: StoredDuel, comparison: Comparison, *,
                   against_key: str | None = None, error: str = "") -> str:
    """The comparison page of one imported duel."""
    manifest = stored.manifest or {}
    lap = manifest.get("lap") or {}
    sender = stored.sender or "No name in the file"
    title = f"{manifest.get('track') or ''} {manifest.get('layout') or ''}".strip()
    parts = [
        _CSS,
        "<div class='duel'>",
        "<p class='muted'><a href='/duels'>&larr; Duels by file</a> · "
        "<a href='/history'>History</a></p>",
        f"<h2>Duel by file &mdash; {_esc(title)}</h2>",
        f"<p><b>{_esc(sender)}</b> · {_esc(manifest.get('car') or '')} · lap "
        f"{int(lap.get('number') or 0)} · <b>{_esc(clock(float(lap.get('time_s') or 0.0)))}</b> · "
        f"{_esc(date_label(lap.get('ended_utc') or lap.get('date_utc')))}</p>",
    ]
    if error:
        parts.append("<p class='msg bad' role='alert'>" + _esc(error) + "</p>")
    if not enabled():
        parts.append("<p><b>Duels by file are switched off.</b> Switch them on at "
                     "<a href='/duels'>Duels by file</a> to see this comparison.</p>")
        parts.append("</div>")
        return "".join(parts)
    parts.append(_honesty_block())
    deadline = str(manifest.get("deadline") or "")
    if deadline:
        passed = ""
        try:
            if date.fromisoformat(deadline) < date.today():
                passed = " That date has passed."
        except ValueError:
            passed = ""
        parts.append(
            "<p class='muted'>The file names <b>" + _esc(day_label(deadline)) + "</b> as the "
            "deadline. Nobody enforces it: there is no server, so the date is only what the "
            "sender wrote." + _esc(passed) + "</p>")
    else:
        parts.append("<p class='muted'>The file names no deadline.</p>")
    parts.append("<h2>The sender's lap</h2>")
    parts.append(_duel_facts_table(stored))
    trace_meta = manifest.get("trace")
    if comparison.trace_clock_s is not None:
        agreement = comparison.trace_agreement_s or 0.0
        parts.append(
            "<p class='muted'>The trace's own clock ends at "
            f"{comparison.trace_clock_s:.3f} s; the file states {float(lap.get('time_s') or 0):.3f} "
            f"s ({abs(agreement):.3f} s apart).</p>")
    parts.append("<h2>Your laps on this car, track and layout</h2>")
    if comparison.whose:
        parts.append("<p class='muted'>These are the laps of the active profile, "
                     f"{_esc(comparison.whose)}.</p>")
    if comparison.unread:
        parts.append(f"<p><b>{comparison.unread} drive(s) of this car and track are still being read</b>, "
                     "so laps may be missing here and the gap may change; load this page again in a "
                     "moment.</p>")
    if not comparison.laps and not comparison.unread:
        parts.append(
            "<p>You have no whole, valid timed lap of this car, track and layout on this PC yet, "
            "so there is nothing to compare the sender's lap with. A lap the game called invalid, "
            "an out-lap, an in-lap or a part lap does not count; neither does another driver's "
            "drive.</p>")
    elif comparison.laps:
        best = comparison.best
        assert best is not None
        gap = comparison.gap_s or 0.0
        if abs(gap) < 0.0005:
            gap_text = (f"The sender's lap and your best {best.label} are the same time to the "
                        "millisecond.")
        elif gap > 0:
            gap_text = (f"The sender's lap is {gap:.3f} s slower than your best {best.label}.")
        else:
            gap_text = (f"The sender's lap is {-gap:.3f} s quicker than your best {best.label}.")
        parts.append("<p class='gap'>" + _esc(gap_text) + "</p>")
        if comparison.conditions_words:
            parts.append("<p class='muted'>" + _esc(comparison.conditions_words) + "</p>")
        shown = comparison.laps[:MAX_LISTED_LAPS]
        rows: list[str] = []
        for item in shown:
            mine = item.time_s - comparison.sender_time_s
            mark = " <b>your best</b>" if item is best else ""
            link = ""
            if trace_meta is not None:
                href = (f"/duels/{stored.id}?against={quote(item.key, safe=':')}")
                link = (" · <a href='" + href + "' title='compare the trace where this lap "
                        "differs'>where it differs</a>")
            rows.append(
                f"<tr><td>lap {item.lap}{mark}{link}</td>"
                f"<td class='num'>{_esc(clock(item.time_s))}</td>"
                f"<td class='num'>{_signed(mine)} s</td>"
                f"<td>{_esc(date_label(item.date_utc))}</td></tr>")
        parts.append(
            "<div class='duelwrap'><table class='duel'><thead><tr><th>your lap</th>"
            "<th class='num'>time</th><th class='num'>gap to the sender</th><th>date</th>"
            "</tr></thead><tbody>" + "".join(rows) + "</tbody></table></div>")
        if comparison.capped:
            parts.append(f"<p class='muted'>The {len(comparison.laps)} laps are listed fastest "
                         f"first; the {comparison.capped} slowest are left out.</p>")
    parts.append("<h2>Where the time differs</h2>")
    if comparison.trace_note:
        note = comparison.trace_note.strip()
        if not note.endswith("."):
            note += "."
        parts.append("<p class='muted'>" + _esc(note) + "</p>")
    elif comparison.curve is not None and comparison.against is not None:
        curve = comparison.curve
        against = comparison.against
        name = ("your best " if against is best else "your ") + against.label
        parts.append(
            "<p class='muted'>Your " + _esc(against.label) + " as the reference and the sender's "
            "trace as the other lap, measured by the app's own time-loss reader. Positive is time "
            "the sender lost against " + _esc(name) + "; negative is time the sender gained.</p>")
        svg = _delta_svg(curve.delta)
        if svg:
            parts.append(svg)
        add = curve.additivity()
        residual = float(add.get("residual_partition_s") or 0.0)
        total = float(curve.total_delta_s)
        curve_words = (
            "<p class='muted'>Over the " + f"{curve.delta.distance_m[0]:,.0f}–"
            f"{curve.delta.distance_m[-1]:,.0f} m" + " both traces cover, the sender's clock is "
            + _esc(_signed(total)) + " s against your lap. The corners and the stretches after "
            "them add up to that delta to within " + f"{abs(residual):.3f} s.")
        if comparison.gap_s is not None and against is best:
            off = float(comparison.gap_s) - total
            if abs(off) >= 0.005:
                curve_words += (
                    " The lap-time gap above is " + f"{float(comparison.gap_s):+.3f} s; the "
                    f"{abs(off):.3f} s between the two is the part at the start and end of the "
                    "lap that only one trace covers, and the small difference between a trace's "
                    "own clock and the game's lap clock.")
        parts.append(curve_words + "</p>")
        unsupported = [str(item) for item in (curve.unsupported or [])]
        if any(item.startswith("line_offset") for item in unsupported):
            parts.append("<p class='muted'>The traces carry no positions, so the difference "
                         "between the two lines is not shown.</p>")
        missing = sorted({item.split(":")[1] for item in unsupported
                          if item.count(":") >= 2 and item.split(":")[1] not in ("absent",)})
        if missing:
            parts.append("<p class='muted'>Not measured: " + _esc(", ".join(missing)) + ".</p>")
        corners = sorted(curve.corners, key=lambda corner: abs(corner.tiled_time_lost_s),
                         reverse=True)[:MAX_LISTED_CORNERS]
        if corners:
            rows = []
            for corner in corners:
                speed = ""
                if corner.min_speed_kmh is not None and corner.reference_min_speed_kmh is not None:
                    speed = (f"{corner.min_speed_kmh:.0f} / "
                             f"{corner.reference_min_speed_kmh:.0f}")
                rows.append(
                    f"<tr><td>corner {corner.number}</td>"
                    f"<td class='num'>{corner.window.start_m:,.0f}–{corner.window.end_m:,.0f} m"
                    "</td>"
                    f"<td class='num'>{_esc(_signed(corner.tiled_time_lost_s))} s</td>"
                    f"<td class='num'>{_esc(speed) if speed else '—'}</td></tr>")
            parts.append(
                "<div class='duelwrap'><table class='duel'><thead><tr><th>where</th>"
                "<th class='num'>metres</th><th class='num'>sender vs you</th>"
                "<th class='num'>speed km/h</th></tr></thead><tbody>"
                + "".join(rows) + "</tbody></table></div>")
            parts.append("<p class='muted'>The six places where the two laps differ most, with the "
                         "stretch after each corner counted with it; the speed is the lowest at "
                         "the corner in km/h, the sender's first and yours second. Every corner "
                         "is in the comparison; these are the largest.</p>")
    parts.append("<h2>Open another duel file</h2>")
    parts.append(_import_form())
    parts.append(
        f"<form method='post' action='/duels/{stored.id}/remove' class='duelform'>"
        "<button type='submit'>Forget this duel file</button> "
        "<span class='muted'>Deletes the imported file and its unpacked trace from this PC. The "
        "sender's copy is not touched.</span></form>")
    parts.append("</div>")
    return "".join(parts)


def multipart_file(content_type: str, body: bytes, field: str = "duel"
                   ) -> tuple[str, bytes] | None:
    """`(filename, bytes)` of the file part named `field` in a multipart/form-data body.

    The app ships no multipart package and needs none for this one form: Python's own `email`
    parser reads the body the browser sent, and only the bytes of the file part are kept.
    """
    from email.parser import BytesParser
    from email.policy import default

    header = (f"Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n").encode("utf-8",
                                                                                   "replace")
    try:
        message = BytesParser(policy=default).parsebytes(header + body)
    except Exception:
        return None
    if not message.is_multipart():
        return None
    parts = list(message.iter_parts())
    for part in parts:
        if part.get_param("name", header="content-disposition") != field:
            continue
        filename = part.get_filename()
        if filename is None:
            continue
        payload = part.get_payload(decode=True)
        return str(filename), bytes(payload or b"")
    for part in parts:
        filename = part.get_filename()
        if filename is not None:
            payload = part.get_payload(decode=True)
            return str(filename), bytes(payload or b"")
    return None
