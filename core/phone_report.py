"""The drive report on a phone or tablet: a finished drive, read-only, served by the second screen.

The second screen (`core/second_screen.py`) has always drawn the live numbers of a drive in
progress. This module is the report of a **finished** drive for the same listener: every lap with
the best lap marked, the ideal lap, the corners that cost the most, and the speed, throttle and
brake of the best lap as one inline SVG. Nothing here touches the recorder or the game, so the
page is the same with the game closed.

**How it is built.** `build()` turns one finished drive into a small JSON payload: the lap rows
from the drive's stored report (`analysis.report.page_report`, the same record the Report tab
prints), the ideal lap from `analysis.theory.theoretical_best` (the same call the Report's ideal
sentence makes), the top corners of one lap compared against the best lap, and the best lap's
three channels downsampled to `CHART_BINS` distance bins (read through
`analysis.timeloss.load_chart_laps`, which parses only the wanted lap). The payload is what is
cached; `render()` turns it into one self-contained HTML page (inline CSS, inline SVG, no external
asset, no dependency).

**Why the listener never builds it.** `page_report` on a 25 km, eight-lap drive measured 1.1 s
cold here (0.04 s warm), and the ideal lap's first build on a cold pool is the app's own 85.6 s
number. The listener is one event loop on one thread, so a build inside `handle()` would block
every poll behind it. `PhoneReportCache` therefore answers from memory or from the cache folder
under the state root (`<state root>/.cache/phone-report/`), keyed on the drive's own files (size
and modification time of `session.json` and every lap file) **and on the pool the ideal lap is summed
over** (`pool_fingerprint`), so a new drive, a deleted lap or a driver's name moves the answer. A miss
starts one background thread named `simcoach-screen-report` that has the payload built and stores it.
The request that missed gets a short page that refreshes itself; the thread is started on the first
miss, not when the listener starts, so a listener that is never asked for a report still adds no thread.

**And the window that records never builds it either.** For the app's own listener the thread only waits:
the build runs in `core.phone_report_worker`, a process of its own, because the listener lives in the
process that records the drive. The build takes **one look** at the sessions folder
(`core.session.one_walk`): on the rig's 161 drives the ideal lap took 2.56 s with it and was not
finished after 70 s without it.

**What it leaves out, and says so.** A `link` (the road from the finish to the start of a layout
whose finish is not its start) and an in-lap are not laps: the lap list leaves them out through
`analysis.report`'s own type rule and names how many were left out. The ideal lap is labelled
estimated wherever it is printed. A channel the recording does not carry is absent from the chart
and named under it, never drawn as zero.

**Colour modes.** White, grey and dark are the app's three (`theme-white`, `theme-grey`,
`theme-dark`, remembered under `simcoach.theme`), with the app's own three squares in the top
right. The page is one column that reads at 375 px (Android Chrome, iPhone Safari): a fluid
layout, no fixed widths, no `:hover` rule and no pointer needed.

**The saved file.** `render(..., standalone=True)` is the same page as one self-contained HTML file
(`core.report_file`, the button on the Report tab and on the phone report): inline CSS and inline
SVG, no address to the server and no external URL, a sentence saying which drive and lap the file
is, and the drive's tips (`analysis.tips`, the same calls the Report tab's Tips panel makes). It
needs no script to show its numbers: the one inline script only switches the three colour modes.
"""

from __future__ import annotations

import hashlib
import html
import json
import queue
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable, Sequence
from urllib.parse import quote

from core import memory, state

#: Bumped when the payload's shape changes, so a file written by another build is not read as this
#: build's answer. The cache file name carries the drive's fingerprint too. Version 2 adds the
#: drive's tips (`analysis.tips`), used by the phone page and by the offline report file.
REPORT_VERSION = 2

#: How many distance bins the best-lap chart keeps. 240 bins is ~0.6 px per bin at 375 px wide and
#: keeps one drive's payload near 20 kB.
CHART_BINS = 240

#: How many corners the phone ranks as "cost most".
TOP_CORNERS = 5

#: How many finished drives the page lists as links to earlier ones.
RECENT_DRIVES = 8

#: Where the built payloads are kept, under the state root's `.cache` (`core.state.cache_directory`).
CACHE_DIRECTORY = "phone-report"

#: How many built payloads are kept on disk. A new drive moves the key of every kept report, so the
#: older files would never be read again.
KEPT_FILES = 60

#: How long a build that failed is said before the next request tries again. A file another program
#: held for a moment must not keep the report away until Sim Coach is restarted.
RETRY_S = 10.0

#: How long the listener reads one answer about the pool before it looks again.
POOL_TTL_S = 2.0

#: How long the thread waits for the build's own process.
WORKER_WAIT_S = 300.0


# ---------------------------------------------------------------------------------------- helpers
def _num(value: Any) -> float | None:
    """A finite number or `None`: never NaN, never a string, never a zero made out of nothing."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number != number or number in (float("inf"), float("-inf")):
        return None
    return number


def _clock(seconds: float | None) -> str:
    if seconds is None:
        return "—"
    minutes, rest = divmod(float(seconds), 60)
    return f"{int(minutes)}:{rest:06.3f}"


def _delta(value: float | None) -> str:
    if value is None:
        return "—"
    return f"{float(value):+.3f}"


def _distance(value: float | None) -> str:
    if value is None:
        return "—"
    metres = float(value)
    if metres >= 1000:
        return f"{metres / 1000:.1f} km"
    return f"{metres:.0f} m"


def _esc(value: Any) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def fingerprint(folder: str | Path) -> str | None:
    """A digest of the drive's own files: `session.json` and every file in `laps/`, by size and
    modification time in nanoseconds — the rule `laps.facts.drive_key` ties a record to its files
    with. `None` when the folder has no `session.json` to read."""
    folder = Path(folder)
    try:
        stat = (folder / "session.json").stat()
    except OSError:
        return None
    digest = hashlib.sha1()
    digest.update(f"{REPORT_VERSION}\0{folder.name}\0{stat.st_size}\0{stat.st_mtime_ns}\0"
                  .encode("utf-8"))
    try:
        entries = sorted((folder / "laps").iterdir(), key=lambda path: path.name)
    except OSError:
        entries = []
    for path in entries:
        try:
            item = path.stat()
        except OSError:
            continue
        digest.update(f"{path.name}\0{item.st_size}\0{item.st_mtime_ns}\0".encode("utf-8"))
    return digest.hexdigest()[:24]


def pool_fingerprint(sessions_dir: str | Path) -> str:
    """A digest of every finished drive in the pool: its `session.json` and its driver's name file.

    The ideal lap on the page is summed over the drives of one car, track and driver, so the kept answer
    is as old as the pool it was summed over. A drive still being recorded is left out: its
    `session.json` is rewritten at every lap, and a page open during a drive must not ask for a build
    at each of them.
    """
    from core import driver
    from core.session import list_session_folders

    digest = hashlib.sha1()
    for folder in sorted(list_session_folders(Path(sessions_dir)), key=lambda path: path.name):
        if (folder / "session.inprogress").exists():
            continue
        try:
            stat = (folder / "session.json").stat()
        except OSError:
            continue
        digest.update(f"{folder.name}\0{stat.st_size}\0{stat.st_mtime_ns}\0{driver.stamp(folder)}\0"
                      .encode("utf-8"))
    return digest.hexdigest()[:16]


def latest_finished(sessions_dir: str | Path) -> Path | None:
    """The newest finished drive in `sessions_dir`, or `None`.

    The listing is `core.session.list_session_folders`' own (newest first); a folder holding
    `session.inprogress` is a drive still being recorded and is not a finished drive.
    """
    from core.session import list_session_folders

    for folder in list_session_folders(Path(sessions_dir)):
        if not (folder / "session.inprogress").exists():
            return folder
    return None


def recent_drives(sessions_dir: str | Path, *, limit: int = RECENT_DRIVES) -> list[dict[str, Any]]:
    """The newest finished drives, for the links under the report: name, date, track, car."""
    from core.session import list_session_folders, read_json

    out: list[dict[str, Any]] = []
    for folder in list_session_folders(Path(sessions_dir)):
        if len(out) >= limit:
            break
        if (folder / "session.inprogress").exists():
            continue
        try:
            meta = read_json(folder / "session.json") or {}
        except (OSError, ValueError):
            meta = {}
        if not isinstance(meta, dict):
            meta = {}
        out.append({
            "session_id": folder.name,
            "date_utc": meta.get("date_utc"),
            "track": meta.get("track"),
            "layout": meta.get("layout"),
            "car": meta.get("car"),
        })
    return out


# ------------------------------------------------------------------------------------------ build
def _lap_rows(report: dict[str, Any]) -> tuple[list[dict[str, Any]], list[int]]:
    """Every lap of the drive the phone lists, and the numbers it leaves out.

    A `link` and an in-lap are not laps (the app's own type rule in `analysis.report`): they are
    left out of the list and counted, so the page can say what was skipped (§13 D2). Every other
    lap — a timed lap, a valid or invalid one, and an out-lap — is a row.
    """
    best = report.get("best_lap")
    if best is None:
        from analysis.report import best_lap_number

        best = best_lap_number(report)
    rows: list[dict[str, Any]] = []
    left_out: list[int] = []
    seen: set[int] = set()
    for lap in list(report.get("laps") or []) + list(report.get("missing") or []):
        if not isinstance(lap, dict):
            continue
        number = lap.get("number")
        if not isinstance(number, int):
            try:
                number = int(number)
            except (TypeError, ValueError):
                continue
        if number in seen:
            continue
        seen.add(number)
        lap_type = str(lap.get("type") or "")
        if lap_type in ("link", "in"):
            left_out.append(number)
            continue
        note = str(lap.get("state_text") or "")
        if not note:
            why = str(lap.get("why_not") or "")
            extra = str(lap.get("not_a_lap") or "")
            note = f"{why} — {extra}" if (why and extra and why != extra) else (why or extra)
        if lap.get("missing") or lap.get("readable") is False:
            note = str(note or "unreadable")
        rows.append({
            "number": number,
            "type": lap_type or "timed",
            "valid": bool(lap.get("valid")),
            "time_s": _num(lap.get("time_s")),
            "delta_s": _num(lap.get("delta_s")),
            "best": number == best,
            "note": str(note),
        })
    rows.sort(key=lambda row: row["number"])
    return rows, sorted(left_out)


def _ideal_block(folder: Path, sessions_dir: Path, error_log: list[str]) -> dict[str, Any]:
    """The ideal lap — `analysis.theory.theoretical_best`, the call the Report's sentence makes."""
    from core import ideal_reason
    from core.session import list_session_folders
    from analysis import theory

    folders = list_session_folders(sessions_dir)
    try:
        ideal = theory.theoretical_best(folder, folders=folders)
    except Exception as exc:            # a page never dies for the ideal (§13 D1)
        error_log.append(f"ideal: {type(exc).__name__}: {exc}")
        return {"present": False, "label": "", "time_s": None, "complete": False,
                "trusted": False, "gain_s": None, "sentence": "",
                "sectors_used": 0, "sectors_total": 0,
                "note": "the ideal lap could not be worked out for this drive"}
    if ideal is None:
        try:
            note = ideal_reason.nothing_to_sum(folder, folders=folders)
        except Exception as exc:
            error_log.append(f"ideal reason: {type(exc).__name__}: {exc}")
            note = ""
        return {"present": False, "label": "", "time_s": None, "complete": False,
                "trusted": False, "gain_s": None, "sentence": "",
                "sectors_used": 0, "sectors_total": 0,
                "note": note or "no ideal lap can be added up for this drive yet"}
    return {
        "present": True,
        "label": str(ideal.label()),
        "time_s": _num(ideal.time_s),
        "complete": bool(ideal.complete),
        "trusted": bool(ideal.trusted),
        "gain_s": _num(ideal.gain_s),
        "sentence": str(ideal.sentence()),
        "sectors_used": int(getattr(ideal, "sectors_used", 0) or 0),
        "sectors_total": int(getattr(ideal, "sectors_total", 0) or 0),
        "note": "",
    }


def _corner_block(report: dict[str, Any], lap: int | None) -> dict[str, Any]:
    """The corners that cost most on one lap against the best lap.

    The default lap is the Report tab's own choice: the slowest valid timed lap that is not the
    reference. A lap picked with `?lap=N` is honoured; the best lap itself, an out-lap and an
    invalid lap say why they have no corner table instead of an empty one.
    """
    reference = report.get("reference_lap")
    laps = [row for row in report.get("laps") or [] if isinstance(row, dict)]
    timed = [row for row in laps
             if row.get("type") == "timed" and row.get("valid") and row.get("number") != reference]
    note = ""
    if lap is None:
        chosen = next((row.get("number") for row in sorted(
            timed, key=lambda row: -(_num(row.get("delta_s")) or 0.0))), None)
        if chosen is None:
            return {"lap": None, "reference": reference, "rows": [], "timed": [row.get("number") for row in timed],
                    "note": "no slower timed lap to compare against the best lap yet"}
    else:
        chosen = lap
        row = next((item for item in laps if item.get("number") == chosen), None)
        if row is None:
            return {"lap": chosen, "reference": reference, "rows": [],
                    "timed": [item.get("number") for item in timed],
                    "note": f"lap {chosen} is not in this drive"}
        if chosen == reference:
            return {"lap": chosen, "reference": reference, "rows": [],
                    "timed": [item.get("number") for item in timed],
                    "note": "this is the best lap: the corners are measured on a slower lap against it"}
        if row.get("type") != "timed" or not row.get("valid"):
            return {"lap": chosen, "reference": reference, "rows": [],
                    "timed": [item.get("number") for item in timed],
                    "note": "an out-lap or an invalid lap is not compared corner by corner"}
    entry = next((item for item in report.get("per_lap") or []
                  if isinstance(item, dict) and item.get("number") == chosen), None)
    if entry is None:
        return {"lap": chosen, "reference": reference, "rows": [],
                "timed": [item.get("number") for item in timed],
                "note": "no corner analysis for this lap"}
    if entry.get("costs_meaningful") is False:
        note = "the recording stalled or jumped inside this lap, so the time costs are not meaningful"
    if entry.get("note"):
        note = str(entry["note"])
    try:
        from core import serve as _serve

        place_of = _serve._corner_place
    except Exception:                   # a build without the app's server module keeps the measured entry
        place_of = lambda corner: corner.get("entry_m") or corner.get("at_m")
    corners = [corner for corner in (entry.get("corners") or [])
               if isinstance(corner, dict) and (corner.get("entry_m") is not None
                                                or corner.get("at_m") is not None)]
    rows = []
    for corner in sorted(corners, key=lambda item: -((_num(item.get("time_lost_s")) or 0.0)
                                                     + (_num(item.get("carry_lost_s")) or 0.0)))[:TOP_CORNERS]:
        lost = _num(corner.get("time_lost_s"))
        carry = _num(corner.get("carry_lost_s")) or 0.0
        rows.append({
            "label": str(corner.get("label") or corner.get("name") or f"corner {corner.get('id')}"),
            "name": corner.get("name"),
            "at_m": _num(place_of(corner)),
            "time_lost_s": lost,
            "carry_lost_s": carry,
            "total_s": round((lost or 0.0) + carry, 3),
            "differences": [str(item) for item in (corner.get("differences") or [])],
        })
    if not rows and not note:
        note = "no corner cost on this lap"
    return {"lap": chosen, "reference": reference, "rows": rows, "note": note,
            "timed": [item.get("number") for item in timed]}


def _tips_block(report: dict[str, Any], errors: list[str]) -> dict[str, Any]:
    """The drive's tips in plain words — the same `analysis.tips` calls the Report tab makes.

    `tips_for_report` picks the top three from the drive's stored findings and `tip_laps` names the
    laps each rests on, exactly as `core.serve._tips_section` prints them. A drive whose findings
    clear no bar gets no rows and no panel (CONTRACT §13 D3); a failure says so in one sentence
    instead of looking like a drive with nothing to say.
    """
    try:
        from analysis import tips as tips_mod

        findings = {finding.finding_id: finding for finding in tips_mod.findings_from_report(report)}
        ranked = tips_mod.tips_for_report(report)
        skipped = tips_mod.unsupported_from_report(report)
    except Exception as exc:            # a page never dies for the tips (§13 D1)
        errors.append(f"tips: {type(exc).__name__}: {exc}")
        return {"rows": [], "skipped": [],
                "note": "the tips could not be worked out for this drive."}
    rows = []
    for tip in ranked:
        rows.append({
            "action": str(tip.action),
            "time_value_s": _num(tip.time_value_s),
            "laps": [int(number) for number in tips_mod.tip_laps(tip, findings)],
        })
    return {"rows": rows, "skipped": [str(note) for note in skipped if note], "note": ""}


def _sample_bins(distances: Sequence[float], values: Sequence[Any], *, mode: str,
                 start: float, span: float, bins: int) -> list[float | None]:
    """One value per distance bin: the mean for a speed, the largest for a 0..1 pedal.

    A bin with no sample — or whose samples are all empty — stays `None`, so the chart has a break
    there instead of a zero the recording never said (§13 D1). `values` may be shorter than
    `distances` (a channel the lap file does not carry): the missing tail is `None`.
    """
    from bisect import bisect_left

    out: list[float | None] = []
    total = min(len(distances), len(values)) if values else 0
    for index in range(bins):
        lo = start + span * index / bins
        hi = start + span * (index + 1) / bins
        first = bisect_left(distances, lo, 0, total) if total else 0
        last = bisect_left(distances, hi, first, total) if total else 0
        picked = [float(values[i]) for i in range(first, last) if values[i] is not None]
        if not picked:
            out.append(None)
        elif mode == "max":
            out.append(max(picked))
        else:
            out.append(sum(picked) / len(picked))
    return out


def _chart_block(folder: Path, best_number: int | None, errors: list[str]) -> tuple[dict[str, Any] | None, str]:
    """Speed, throttle and brake of the best lap, downsampled for one inline SVG."""
    if best_number is None:
        return None, "no valid timed lap to draw"
    from analysis import timeloss

    try:
        charts = timeloss.load_chart_laps(folder, [int(best_number)])
    except Exception as exc:
        errors.append(f"chart: {type(exc).__name__}: {exc}")
        return None, "the best lap could not be read for the chart"
    trace = next((item for item in charts.traces if item.number == best_number), None) or charts.reference
    if trace is None or len(trace.s) < 2:
        return None, "the best lap has no distance samples to draw"
    distances = list(trace.s)
    start, end = float(distances[0]), float(distances[-1])
    span = end - start
    if span <= 0:
        return None, "the best lap has no distance samples to draw"
    channels = trace.channels or {}
    speed_raw = list(channels.get("speed_kmh") or [])
    throttle_raw = list(channels.get("throttle") or [])
    brake_raw = list(channels.get("brake") or [])
    missing = [name for name, values in (("speed", speed_raw), ("throttle", throttle_raw),
                                         ("brake", brake_raw))
               if len(values) != len(distances)]
    speed = None if "speed" in missing else _sample_bins(distances, speed_raw, mode="mean",
                                                         start=start, span=span, bins=CHART_BINS)
    throttle = None if "throttle" in missing else _sample_bins(distances, throttle_raw, mode="max",
                                                               start=start, span=span, bins=CHART_BINS)
    brake = None if "brake" in missing else _sample_bins(distances, brake_raw, mode="max",
                                                         start=start, span=span, bins=CHART_BINS)
    centres = [round(start + span * (index + 0.5) / CHART_BINS, 1) for index in range(CHART_BINS)]
    top = max([value for value in (speed or []) if value is not None] or [0.0])
    v_max = max(50.0, float(int(top / 50.0 + 0.999) * 50))
    return {
        "lap": int(best_number),
        "start_m": round(start, 1),
        "end_m": round(end, 1),
        "length_m": round(span, 1),
        "v_max": v_max,
        "top_kmh": round(top, 1),
        "d": centres,
        "speed": [None if value is None else round(value, 1) for value in speed] if speed is not None else None,
        "throttle": [None if value is None else round(value, 3) for value in throttle] if throttle is not None else None,
        "brake": [None if value is None else round(value, 3) for value in brake] if brake is not None else None,
        "missing": missing,
    }, ""


def build(folder: str | Path, *, sessions_dir: str | Path | None = None,
          lap: int | None = None) -> dict[str, Any]:
    """The small payload one finished drive's phone report is drawn from, from **one look** at the pool.

    `sessions_dir` is the drive pool the ideal lap is summed over (the listener's own sessions
    folder); `lap` picks the lap whose corners are shown, `None` for the Report tab's default.
    """
    from core.session import one_walk

    with one_walk():
        return _build(folder, sessions_dir=sessions_dir, lap=lap)


def build_elsewhere(folder: str | Path, *, sessions_dir: str | Path | None = None,
                    lap: int | None = None) -> dict[str, Any]:
    """`build`'s payload, worked out by `core.phone_report_worker` instead of in this process.

    Raises `RuntimeError` with the process's last line when it failed: the page says so, and the next
    request after `RETRY_S` tries again. It is never built here instead, because that is the load this
    exists to keep out of the window that records.
    """
    from core import no_window
    from core.session import project_root

    folder = Path(folder)
    pool = Path(sessions_dir) if sessions_dir is not None else folder.parent
    args = [f"--pool={pool}", f"--session={folder.name}"]
    if lap is not None:
        args.append(f"--lap={int(lap)}")
    with tempfile.TemporaryDirectory(prefix="simcoach-phone-", ignore_cleanup_errors=True) as place:
        out = Path(place) / "report.json"
        plan = no_window.launch("core.phone_report_worker", *args, f"--out={out}")
        try:
            done = subprocess.run(plan["argv"], env=plan["env"], cwd=str(project_root()),
                                  creationflags=plan["creationflags"], stdin=subprocess.DEVNULL,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                  timeout=WORKER_WAIT_S)
        except subprocess.TimeoutExpired:
            raise RuntimeError(f"not finished after {WORKER_WAIT_S:g} s") from None
        if done.returncode != 0:
            last = done.stderr.decode("utf-8", "replace").strip().splitlines()[-1:]
            raise RuntimeError(last[0] if last else f"exit code {done.returncode}")
        return json.loads(out.read_text(encoding="utf-8"))


def _build(folder: str | Path, *, sessions_dir: str | Path | None = None,
           lap: int | None = None) -> dict[str, Any]:
    started = time.perf_counter()
    folder = Path(folder)
    from analysis import report as report_mod
    from core.session import read_json

    report = report_mod.page_report(folder)
    try:
        meta = read_json(folder / "session.json") or {}
    except (OSError, ValueError):
        meta = {}
    if not isinstance(meta, dict):
        meta = {}
    errors: list[str] = []
    laps, left_out = _lap_rows(report)
    best_number = report.get("best_lap")
    if best_number is None:
        from analysis.report import best_lap_number

        best_number = best_lap_number(report)
    best_row = next((row for row in laps if row.get("number") == best_number), None)
    best = ({"number": int(best_number), "time_s": _num(best_row.get("time_s"))}
            if best_number is not None and best_row is not None else None)
    pool = Path(sessions_dir) if sessions_dir is not None else None
    if pool is None:
        from core import serve

        pool = serve.SESSIONS_DIR
    ideal = _ideal_block(folder, pool, errors)
    corners = _corner_block(report, lap)
    tips = _tips_block(report, errors)
    chart, chart_note = _chart_block(folder, int(best_number) if best_number is not None else None, errors)
    notes = [str(note) for note in (report.get("notes") or []) if note]
    payload = {
        "v": REPORT_VERSION,
        "session_id": folder.name,
        "game": meta.get("game") or report.get("game"),
        "track": report.get("track") or meta.get("track"),
        "layout": report.get("layout") or meta.get("layout"),
        "car": report.get("car") or meta.get("car"),
        "car_class": report.get("car_class") or meta.get("car_class"),
        "date_utc": report.get("date_utc") or meta.get("date_utc"),
        "source": meta.get("source"),
        "track_length_m": _num(report.get("lap_length_m") or report.get("track_length_m")),
        "best_lap": int(best_number) if best_number is not None else None,
        "reference_lap": report.get("reference_lap"),
        "best": best,
        "laps": laps,
        "left_out": left_out,
        "ideal": ideal,
        "corners": corners,
        "tips": tips,
        "chart": chart,
        "chart_note": chart_note,
        "notes": notes,
        "errors": errors,
        "built_at": round(time.time(), 3),
        "build_s": round(time.perf_counter() - started, 3),
    }
    return payload


# ----------------------------------------------------------------------------------------- render
_CSS = """
:root {
  --bg: #fff; --fg: #1d1d1f; --muted: #6b6b70; --border: #e6e6ea; --border2: #eee;
  --panel: #fff; --input: #fafafa; --bad: #b3261e; --good: #1e8e3e; --sel: #1d4ed8;
  --sel-bg: #eef2ff; --grid: #f0f0f3; --axis: #8a8a90;
  --speed: #1d4ed8; --throttle: #1e8e3e; --brake: #b3261e; --star: #a16207;
}
html.theme-grey {
  --bg: #f2f2f4; --fg: #1d1d1f; --muted: #5c5c62; --border: #d8d8de; --border2: #e4e4e8;
  --panel: #fbfbfc; --input: #ececef; --bad: #a51d17; --good: #187a35; --sel: #1d4ed8;
  --sel-bg: #e6ecfd; --grid: #e6e6ea; --axis: #70707a;
  --speed: #1d4ed8; --throttle: #187a35; --brake: #a51d17; --star: #8a5306;
}
html.theme-dark {
  --bg: #16171a; --fg: #e8e8ec; --muted: #a0a0aa; --border: #33343a; --border2: #2a2b30;
  --panel: #1f2024; --input: #26272c; --bad: #ff8a80; --good: #6dd58c; --sel: #7aa2ff;
  --sel-bg: #263149; --grid: #2c2d33; --axis: #9a9aa4;
  --speed: #7aa2ff; --throttle: #6dd58c; --brake: #ff8a80; --star: #fbbf24;
}
* { box-sizing: border-box; }
html, body { margin: 0; padding: 0; }
body { font: 15px/1.5 system-ui, sans-serif; color: var(--fg); background: var(--bg);
       max-width: 42rem; margin: 0 auto; padding: .7rem .65rem 2rem;
       transition: background .15s; }
h1 { font-size: 1.2rem; margin: 0 0 .1rem; line-height: 1.25; }
h2 { font-size: .98rem; margin: 1.1rem 0 .35rem; }
p { margin: .35rem 0; }
.muted { color: var(--muted); }
.small { font-size: .8rem; }
.themes { position: fixed; top: .55rem; right: .6rem; display: flex; gap: .3rem; z-index: 50; }
.themes button { width: 1.2rem; height: 1.2rem; padding: 0; border-radius: 3px;
                 border: 1px solid var(--muted); cursor: pointer; }
.themes button.on { outline: 2px solid var(--sel); outline-offset: 1px; }
.themes button.t-white { background: #fff; }
.themes button.t-grey { background: #d9d9de; }
.themes button.t-dark { background: #16171a; }
.cards { display: flex; flex-wrap: wrap; gap: .45rem; margin: .6rem 0 .2rem; }
.card { flex: 1 1 9rem; min-width: 0; border: 1px solid var(--border); border-radius: 8px;
        padding: .5rem .6rem; background: var(--panel); }
.card .label { display: block; font-size: .68rem; text-transform: uppercase; letter-spacing: .05em;
               color: var(--muted); }
.card .value { display: block; font-size: 1.35rem; font-variant-numeric: tabular-nums;
               letter-spacing: -.01em; }
.card .note { display: block; font-size: .74rem; color: var(--muted); }
ol.laps, ol.corners, ol.tips { list-style: none; margin: .2rem 0 .2rem; padding: 0; }
ol.tips li { padding: .28rem .05rem; border-bottom: 1px solid var(--border2); overflow-wrap: anywhere; }
p.saved { border: 1px solid var(--border); border-radius: 8px; padding: .45rem .6rem;
          margin: .5rem 0 .3rem; background: var(--panel); font-size: .86rem; }
li.lap { padding: .3rem .05rem; border-bottom: 1px solid var(--border2); }
/* the columns are the row's own box: a timed lap's row is a link, and a grid lays out only its children */
.laprow { display: grid; grid-template-columns: 3rem 1fr auto; align-items: baseline; gap: .1rem .45rem;
          color: inherit; text-decoration: none; }
li.lap .lapno { font-weight: 600; font-variant-numeric: tabular-nums; white-space: nowrap; }
li.lap .laptime { font-variant-numeric: tabular-nums; font-size: 1.02rem; }
li.lap .lapdelta { font-variant-numeric: tabular-nums; text-align: right; font-size: .86rem;
                   color: var(--muted); }
li.lap .lapdelta.bad { color: var(--bad); }
li.lap .lapnote { grid-column: 1 / -1; font-size: .74rem; color: var(--muted);
                  overflow-wrap: anywhere; }
li.lap.bad .laptime, li.lap.bad .lapno { color: var(--muted); }
li.lap.best .lapno { color: var(--star); }
li.corner { padding: .38rem 0; border-bottom: 1px solid var(--border2); }
li.corner .chead { display: flex; flex-wrap: wrap; gap: .15rem .4rem; align-items: baseline; }
li.corner .cname { font-weight: 600; }
li.corner .closs { font-variant-numeric: tabular-nums; font-weight: 600; color: var(--bad); }
li.corner .cwhere { color: var(--muted); font-size: .8rem; }
li.corner .cdiff { display: block; color: var(--muted); font-size: .78rem; margin-top: .1rem;
                   overflow-wrap: anywhere; }
.links { display: flex; flex-wrap: wrap; gap: .3rem; margin: .4rem 0 .2rem; }
.links a { display: inline-block; border: 1px solid var(--border); border-radius: 999px;
           padding: .1rem .55rem; font-size: .8rem; color: var(--fg); text-decoration: none;
           background: var(--input); }
.legend { display: flex; flex-wrap: wrap; gap: .2rem .8rem; font-size: .78rem; color: var(--muted);
          margin: .1rem 0 .2rem; }
.legend .key { display: inline-flex; align-items: center; gap: .3rem; white-space: nowrap; }
.legend .swatch { display: inline-block; width: .85rem; height: .32rem; border-radius: 2px; }
.legend .swatch.speed { background: var(--speed); }
.legend .swatch.throttle { background: var(--throttle); }
.legend .swatch.brake { background: var(--brake); }
svg.chart { width: 100%; height: auto; display: block; border: 1px solid var(--border);
            border-radius: 8px; background: var(--panel); }
svg.chart .grid { stroke: var(--grid); stroke-width: 1; vector-effect: non-scaling-stroke; }
svg.chart .axis { stroke: var(--axis); stroke-width: 1; vector-effect: non-scaling-stroke; }
svg.chart .axis-text { fill: var(--muted); font-size: 8px; }
svg.chart .speed-line { fill: none; stroke: var(--speed); stroke-width: 1.6;
                        stroke-linejoin: round; vector-effect: non-scaling-stroke; }
svg.chart .thr-area { fill: var(--throttle); opacity: .55; }
svg.chart .brk-area { fill: var(--brake); opacity: .65; }
details.recent { margin-top: 1.2rem; font-size: .86rem; }
details.recent summary { cursor: pointer; color: var(--muted); }
details.recent ul { list-style: none; padding: 0; margin: .3rem 0 0; }
details.recent li { padding: .2rem 0; border-bottom: 1px solid var(--border2); }
details.recent a { color: var(--fg); text-decoration: none; }
details.recent a .muted { font-size: .78rem; }
footer { margin-top: 1.4rem; font-size: .76rem; color: var(--muted); }
.notice { border: 1px solid var(--border); border-radius: 8px; padding: .8rem .9rem;
          margin-top: 1rem; background: var(--panel); }
@media (min-width: 700px) { body { font-size: 16px; } }
"""

_THEME_SCRIPT = """
(function () {
  var buttons = document.querySelectorAll('.themes button');
  function apply(name) {
    var mode = (name === 'grey' || name === 'dark') ? name : 'white';
    document.documentElement.className = 'theme-' + mode;
    for (var i = 0; i < buttons.length; i++) {
      var on = buttons[i].getAttribute('data-theme') === mode;
      if (on) buttons[i].classList.add('on'); else buttons[i].classList.remove('on');
    }
  }
  for (var j = 0; j < buttons.length; j++) {
    buttons[j].addEventListener('click', function (event) {
      var name = event.currentTarget.getAttribute('data-theme');
      apply(name);
      try { localStorage.setItem('simcoach.theme', name); } catch (error) {}
    });
  }
  try { apply(localStorage.getItem('simcoach.theme') || 'white'); } catch (error) {}
})();
"""

_HEAD_THEME = ("<script>try { document.documentElement.className = 'theme-' + "
               "(localStorage.getItem('simcoach.theme') || 'white'); } catch (error) {}</script>")

_THEME_BUTTONS = ('<div class="themes" role="group" aria-label="colour mode">'
                  '<button type="button" class="t-white" data-theme="white" title="white"></button>'
                  '<button type="button" class="t-grey" data-theme="grey" title="light grey"></button>'
                  '<button type="button" class="t-dark" data-theme="dark" title="dark"></button>'
                  '</div>')


def _page(title: str, body: str, *, refresh_s: int | None = None) -> str:
    refresh = (f'<meta http-equiv="refresh" content="{int(refresh_s)}">'
               if refresh_s else "")
    return (f"<!doctype html>\n<html lang=\"en\" class=\"theme-white\"><head><meta charset=\"utf-8\">"
            f"<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
            f"{refresh}<title>Sim Coach · {_esc(title)}</title>"
            f"{_HEAD_THEME}<style>{_CSS}</style></head><body>"
            f"{_THEME_BUTTONS}{body}"
            f"<script>{_THEME_SCRIPT}</script></body></html>\n")


def render_notice(title: str, sentence: str, *, token: str = "", refresh_s: int | None = None,
                  back: str | None = None) -> str:
    """A short page for the three states that are not a report: no drive, building, failed."""
    link = ""
    if back:
        href = back + ("&" if "?" in back else "?") + "t=" + quote(token)
        link = f'<p class="small"><a href="{_esc(href)}">try again</a></p>'
    body = (f"<h1>{_esc(title)}</h1>"
            f"<div class=\"notice\"><p>{_esc(sentence)}</p>{link}</div>"
            f"<footer>Sim Coach · read-only · this page works with the game closed</footer>")
    return _page(title, body, refresh_s=refresh_s)


def _chart_svg(chart: dict[str, Any]) -> str:
    distances = [float(value) for value in (chart.get("d") or [])]
    if len(distances) < 2:
        return ""
    d0 = _num(chart.get("start_m"))
    d1 = _num(chart.get("end_m"))
    if d0 is None:
        d0 = distances[0]
    if d1 is None:
        d1 = distances[-1]
    span = max(d1 - d0, 1.0)
    width, height = 360.0, 236.0
    left, right = 30.0, 6.0
    plot_w = width - left - right
    speed_top, speed_bottom = 10.0, 118.0
    thr_top, thr_bottom = 132.0, 158.0
    brk_top, brk_bottom = 168.0, 194.0
    v_max = float(chart.get("v_max") or 50.0)

    def x_of(distance: float) -> float:
        return left + (distance - d0) / span * plot_w

    def speed_y(value: float) -> float:
        clamped = min(max(value, 0.0), v_max)
        return speed_bottom - (clamped / v_max) * (speed_bottom - speed_top)

    def pedal_y(value: float, top: float, bottom: float) -> float:
        return bottom - min(max(value, 0.0), 1.0) * (bottom - top)

    def line_path(values: Sequence[Any], y_of: Callable[[float], float]) -> str:
        parts: list[str] = []
        current: list[tuple[float, float]] = []
        for distance, value in zip(distances, values):
            if value is None:
                if len(current) >= 2:
                    parts.append("M" + " L".join(f"{px:.1f},{py:.1f}" for px, py in current))
                current = []
            else:
                current.append((x_of(distance), y_of(float(value))))
        if len(current) >= 2:
            parts.append("M" + " L".join(f"{px:.1f},{py:.1f}" for px, py in current))
        return " ".join(parts)

    def area_path(values: Sequence[Any], y_of: Callable[[float], float], base: float) -> str:
        parts: list[str] = []
        current: list[tuple[float, float]] = []
        for distance, value in zip(distances, values):
            if value is None:
                if current:
                    parts.append(_area(current, base))
                current = []
            else:
                current.append((x_of(distance), y_of(float(value))))
        if current:
            parts.append(_area(current, base))
        return " ".join(parts)

    def _area(points: list[tuple[float, float]], base: float) -> str:
        head = f"M{points[0][0]:.1f},{base:.1f}"
        body = " L".join(f"{px:.1f},{py:.1f}" for px, py in points)
        return f"{head} L{body} L{points[-1][0]:.1f},{base:.1f} Z"

    bits: list[str] = []
    # distance grid: quarters, with the three labels the axis has room for
    for share in (0.0, 0.25, 0.5, 0.75, 1.0):
        x = left + share * plot_w
        bits.append(f'<line class="grid" x1="{x:.1f}" y1="{speed_top:.1f}" x2="{x:.1f}" '
                    f'y2="{brk_bottom:.1f}"/>')
    for share in (0.0, 0.5, 1.0):
        x = left + share * plot_w
        label = _distance(d0 + share * span)
        anchor = "start" if share == 0.0 else ("end" if share == 1.0 else "middle")
        bits.append(f'<text class="axis-text" x="{x:.1f}" y="212" text-anchor="{anchor}">'
                    f'{_esc(label)}</text>')
    # speed grid: zero, half, full
    for share in (0.0, 0.5, 1.0):
        y = speed_bottom - share * (speed_bottom - speed_top)
        bits.append(f'<line class="grid" x1="{left:.1f}" y1="{y:.1f}" x2="{width - right:.1f}" '
                    f'y2="{y:.1f}"/>')
    bits.append(f'<text class="axis-text" x="{left - 3:.1f}" y="{speed_top + 8:.1f}" '
                f'text-anchor="end">{_esc(f"{v_max:.0f}")}</text>')
    bits.append(f'<text class="axis-text" x="{left - 3:.1f}" y="{speed_bottom:.1f}" '
                f'text-anchor="end">0</text>')
    bits.append(f'<text class="axis-text" x="{left + 2:.1f}" y="{speed_top + 8:.1f}">km/h</text>')
    # each lane's baseline
    for top, bottom in ((speed_top, speed_bottom), (thr_top, thr_bottom), (brk_top, brk_bottom)):
        bits.append(f'<line class="axis" x1="{left:.1f}" y1="{bottom:.1f}" '
                    f'x2="{width - right:.1f}" y2="{bottom:.1f}"/>')
    speed = chart.get("speed")
    throttle = chart.get("throttle")
    brake = chart.get("brake")
    if speed:
        bits.append(f'<path class="speed-line" data-chart="speed" d="{line_path(speed, speed_y)}"/>')
    if throttle:
        bits.append(f'<path class="thr-area" data-chart="throttle" '
                    f'd="{area_path(throttle, lambda v: pedal_y(v, thr_top, thr_bottom), thr_bottom)}"/>')
    if brake:
        bits.append(f'<path class="brk-area" data-chart="brake" '
                    f'd="{area_path(brake, lambda v: pedal_y(v, brk_top, brk_bottom), brk_bottom)}"/>')
    title = f"Speed, throttle and brake of the best lap (lap {chart.get('lap')})"
    label = (f"speed in km/h on top, throttle and brake below, against distance in metres "
             f"from {d0:.0f} to {d1:.0f}")
    return (f'<svg class="chart" viewBox="0 0 {width:.0f} {height:.0f}" role="img" '
            f'aria-label="{_esc(label)}"><title>{_esc(title)}</title>'
            f'<desc>{_esc(label)}</desc>{"".join(bits)}</svg>')


def _pretty_date(date_utc: Any) -> str:
    text = str(date_utc or "")
    if not text:
        return "date unknown"
    try:
        from datetime import datetime

        moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return text
    return f"{moment.day} {moment:%b %H:%M}"


def _laps_text(laps: Sequence[int]) -> str:
    """`lap 6` / `laps 5, 6` — the laps a tip rests on, as the Report tab prints them."""
    if not laps:
        return ""
    return ("lap " if len(laps) == 1 else "laps ") + ", ".join(str(int(number)) for number in laps)


def _file_sentence(payload: dict[str, Any]) -> str:
    """One sentence saying which drive and which lap a saved report file is."""
    date = _pretty_date(payload.get("date_utc"))
    car = str(payload.get("car") or "").strip()
    where = " · ".join(str(bit) for bit in (payload.get("track"), payload.get("layout")) if bit)
    bits = [bit for bit in (date if date != "date unknown" else "", car, where) if bit]
    drive = ", ".join(bits) if bits else "this drive"
    corners = payload.get("corners") or {}
    chosen = corners.get("lap")
    reference = corners.get("reference")
    if chosen is not None and reference is not None and int(chosen) == int(reference):
        lap_text = f"for lap {int(chosen)}, the best lap of the drive"
    elif chosen is not None and reference is not None:
        lap_text = f"for lap {int(chosen)} against lap {int(reference)}"
    elif chosen is not None:
        lap_text = f"for lap {int(chosen)}"
    else:
        lap_text = "for the best lap, with no slower timed lap to compare yet"
    return (f"This file is the drive report of {drive}, {lap_text}. "
            f"Open it on any phone or computer; it needs no connection.")


def render(payload: dict[str, Any], *, token: str = "",
           recent: Sequence[dict[str, Any]] = (), standalone: bool = False,
           lap: int | None = None) -> str:
    """The phone report page for one built payload: one column, inline SVG, three colour modes.

    `standalone=True` is the one self-contained file a driver saves (`core.report_file`): the same
    report with no link to the server (every address gone, `other drives` left out), a sentence
    saying which drive and lap it is, and a title naming the drive. It is complete without a script;
    the one inline script only switches the three colour modes. `lap` is the lap the request asked
    for (`None` for the default), so the save link asks for the same answer the page was drawn from.
    """
    session_id = str(payload.get("session_id") or "")
    token_q = quote(token)
    base = f"/report?t={token_q}"
    if session_id:
        base += f"&s={quote(session_id)}"

    def lap_href(number: int) -> str:
        return f"{base}&lap={int(number)}"

    best = payload.get("best") or {}
    best_number = payload.get("best_lap")
    ideal = payload.get("ideal") or {}
    laps = list(payload.get("laps") or [])
    left_out = [num for num in (payload.get("left_out") or []) if isinstance(num, int)]
    corners = payload.get("corners") or {}
    tips = payload.get("tips") or {}
    chart = payload.get("chart")

    parts: list[str] = []
    where = " · ".join(str(bit) for bit in (
        payload.get("car"), payload.get("track"), payload.get("layout")) if bit)
    parts.append("<h1>Drive report</h1>")
    meta_line = " · ".join(str(bit) for bit in (
        _pretty_date(payload.get("date_utc")), payload.get("game"),
        payload.get("source")) if bit)
    if where:
        parts.append(f'<p class="muted small">{_esc(where)}</p>')
    if meta_line:
        parts.append(f'<p class="muted small">{_esc(meta_line)}</p>')
    if standalone:
        # the one sentence that says which drive and which lap this saved file is
        parts.append(f'<p class="saved">{_esc(_file_sentence(payload))}</p>')
    else:
        file_href = base + "&download=1"
        if lap is not None:
            file_href += f"&lap={int(lap)}"
        parts.append(f'<p class="small"><a href="{_esc(file_href)}">save this report as one '
                     f'file</a> <span class="muted">— one HTML file that opens offline on any '
                     f'phone or computer</span></p>')

    # the two headline cards: the best lap and the ideal lap
    cards = []
    if best.get("number") is not None:
        cards.append(
            f'<div class="card"><span class="label">best lap ★</span>'
            f'<span class="value">{_esc(_clock(best.get("time_s")))}</span>'
            f'<span class="note">lap {_esc(best.get("number"))}</span></div>')
    else:
        cards.append('<div class="card"><span class="label">best lap</span>'
                     '<span class="value">—</span><span class="note">no valid timed lap yet</span></div>')
    if ideal.get("present"):
        note = ideal.get("label") or ""
        if ideal.get("gain_s") is not None and ideal.get("trusted"):
            gain = float(ideal["gain_s"])
            note = f"estimated · {abs(gain):.3f} s {'given away' if gain >= 0 else 'gained'}"
        cards.append(
            f'<div class="card"><span class="label">ideal lap</span>'
            f'<span class="value">{_esc(_clock(ideal.get("time_s")))}</span>'
            f'<span class="note">{_esc(note)}</span></div>')
    else:
        cards.append('<div class="card"><span class="label">ideal lap</span>'
                     '<span class="value">—</span>'
                     '<span class="note">not quoted for this drive</span></div>')
    parts.append('<div class="cards">' + "".join(cards) + "</div>")
    if ideal.get("present") and ideal.get("sentence"):
        parts.append(f'<p class="muted small">{_esc(ideal["sentence"])}</p>')
    elif not ideal.get("present") and ideal.get("note"):
        parts.append(f'<p class="muted small">{_esc(ideal["note"])}</p>')

    # the drive's tips in plain words, as the Report tab's Tips panel prints them
    tip_rows = list(tips.get("rows") or [])
    tip_skipped = [str(note) for note in (tips.get("skipped") or []) if note]
    if tip_rows:
        items = []
        for tip in tip_rows:
            laps_used = [int(number) for number in (tip.get("laps") or [])
                         if isinstance(number, int)]
            value = _num(tip.get("time_value_s"))
            meta = "" if value is None else f"{value:.2f} s"
            extra = _laps_text(laps_used)
            meta = (meta + (" · " if meta and extra else "") + extra) if (meta or extra) else ""
            items.append(f'<li><b>{_esc(tip.get("action"))}</b>'
                         + (f' <span class="muted">({_esc(meta)})</span>' if meta else "")
                         + "</li>")
        parts.append("<h2>Tips</h2>")
        parts.append('<ol class="tips">' + "".join(items) + "</ol>")
        if tip_skipped:
            parts.append(f'<p class="muted small">{_esc("; ".join(tip_skipped))}</p>')
    elif tips.get("note"):
        parts.append(f'<p class="muted small">{_esc(tips.get("note"))}</p>')

    # every lap, newest first, as the Report tab's table lists them
    parts.append(f"<h2>Laps <span class=\"muted small\">({len(laps)})</span></h2>")
    if laps:
        items = []
        for lap in sorted(laps, key=lambda row: int(row.get("number") or 0), reverse=True):
            number = int(lap.get("number") or 0)
            classes = ["lap"]
            if lap.get("best"):
                classes.append("best")
            if not lap.get("valid"):
                classes.append("bad")
            star = " ★" if lap.get("best") else ""
            time_text = _clock(lap.get("time_s"))
            delta = lap.get("delta_s")
            delta_text = "—" if delta is None else f"{float(delta):+.3f}"
            delta_class = "lapdelta bad" if (delta is not None and float(delta) > 0) else "lapdelta"
            note = str(lap.get("note") or "")
            if lap.get("best") and not note:
                note = "best lap"
            row_inner = (
                f'<span class="lapno">{number}{star}</span>'
                f'<span class="laptime">{_esc(time_text)}</span>'
                f'<span class="{delta_class}">{_esc(delta_text)}</span>'
                + (f'<span class="lapnote">{_esc(note)}</span>' if note else ""))
            if lap.get("type") == "timed" and not standalone:
                items.append(f'<li class="{" ".join(classes)}"><a class="laprow" href="'
                             f'{_esc(lap_href(number))}">{row_inner}</a></li>')
            else:
                items.append(f'<li class="{" ".join(classes)}"><div class="laprow">{row_inner}</div></li>')
        parts.append('<ol class="laps">' + "".join(items) + "</ol>")
    else:
        parts.append('<p class="muted">This drive lists no lap to show.</p>')
    if left_out:
        word = "lap" if len(left_out) == 1 else "laps"
        parts.append(f'<p class="muted small">Left out: {len(left_out)} {word} that '
                     f'{"is" if len(left_out) == 1 else "are"} not a lap — an in-lap or the road '
                     f'from the finish to the start ({", ".join(str(n) for n in left_out)}).</p>')

    # the corners that cost most on the chosen lap against the best lap
    chosen = corners.get("lap")
    reference = corners.get("reference")
    if chosen is not None and reference is not None:
        parts.append(f"<h2>Corners that cost most — lap {int(chosen)} against lap {int(reference)}</h2>")
    else:
        parts.append("<h2>Corners that cost most</h2>")
    rows = list(corners.get("rows") or [])
    if rows:
        items = []
        for corner in rows:
            lost = corner.get("time_lost_s")
            carry = corner.get("carry_lost_s") or 0.0
            total = corner.get("total_s")
            where_m = corner.get("at_m")
            head = (f'<span class="cname">{_esc(corner.get("label"))}</span>'
                    f'<span class="cwhere">{_esc(_distance(where_m))}</span>'
                    f'<span class="closs">+{float(total or 0.0):.3f} s</span>')
            detail = f"{_delta(lost)} s in the corner"
            if carry:
                detail += f", {float(carry):+.3f} s on the way out"
            diff = str("; ".join(str(item) for item in (corner.get("differences") or [])))
            items.append(
                f'<li class="corner"><span class="chead">{head}</span>'
                f'<span class="cwhere small">{_esc(detail)}</span>'
                + (f'<span class="cdiff">{_esc(diff)}</span>' if diff else "")
                + "</li>")
        parts.append('<ol class="corners">' + "".join(items) + "</ol>")
    if corners.get("note"):
        parts.append(f'<p class="muted small">{_esc(corners.get("note"))}</p>')
    timed_numbers = [int(n) for n in (corners.get("timed") or []) if isinstance(n, int)]
    if len(timed_numbers) > 1:
        if standalone:
            names = ", ".join(f"lap {number}" for number in timed_numbers)
            parts.append(f'<p class="muted small">corners for: {_esc(names)}</p>')
        else:
            links = "".join(f'<a href="{_esc(lap_href(number))}">lap {number}</a>'
                            for number in timed_numbers)
            parts.append('<div class="links"><span class="muted small">corners for:</span>'
                         + links + "</div>")

    # speed, throttle and brake of the best lap
    if chart:
        legend = ['<span class="key"><span class="swatch speed"></span>speed</span>',
                  '<span class="key"><span class="swatch throttle"></span>throttle</span>',
                  '<span class="key"><span class="swatch brake"></span>brake</span>']
        if chart.get("top_kmh") is not None:
            legend.append(f'<span class="key">top {float(chart["top_kmh"]):.0f} km/h</span>')
        parts.append("<h2>Best lap — speed, throttle and brake</h2>")
        parts.append('<div class="legend">' + "".join(legend) + "</div>")
        parts.append(_chart_svg(chart))
        missing = [str(item) for item in (chart.get("missing") or [])]
        if missing:
            parts.append(f'<p class="muted small">the best lap’s recording does not carry: '
                         f'{_esc(", ".join(missing))}</p>')
        parts.append(f'<p class="muted small">lap {int(chart.get("lap") or 0)} · '
                     f'{_esc(_distance(chart.get("length_m")))}</p>')
    elif payload.get("chart_note"):
        parts.append("<h2>Best lap — speed, throttle and brake</h2>")
        parts.append(f'<p class="muted small">{_esc(payload.get("chart_note"))}</p>')

    notes = [str(note) for note in (payload.get("notes") or []) if note]
    if notes:
        # folded: a drive's notes can be a crash sentence per lap, which is not what the phone opens for
        parts.append('<details class="recent"><summary>notes from the recording</summary><p class="muted '
                     'small">' + "<br>".join(_esc(note) for note in notes) + "</p></details>")

    if recent and not standalone:
        items = []
        for drive in recent:
            name = str(drive.get("session_id") or "")
            if not name:
                continue
            label = " · ".join(str(bit) for bit in (drive.get("track"), drive.get("layout"),
                                                   drive.get("car")) if bit) or name
            current = ' aria-current="page"' if name == session_id else ""
            items.append(f'<li><a href="/report?t={token_q}&amp;s={quote(name)}"{current}>'
                         f'{_esc(label)}</a> <span class="muted">'
                         f'{_esc(_pretty_date(drive.get("date_utc")))}</span></li>')
        if items:
            parts.append('<details class="recent"><summary>other drives</summary><ul>'
                         + "".join(items) + "</ul></details>")

    if standalone:
        parts.append("<footer>Sim Coach · one report file · opens offline · works with the game closed</footer>")
    else:
        parts.append("<footer>Sim Coach · read-only · works with the game closed</footer>")
    title = "drive report"
    if standalone:
        bits = [str(bit) for bit in (payload.get("track"), payload.get("layout")) if bit]
        date = _pretty_date(payload.get("date_utc"))
        if date != "date unknown":
            bits.append(date)
        if bits:
            title = "drive report · " + " · ".join(bits)
    return _page(title, "".join(parts))


# ------------------------------------------------------------------------------------------ cache
class PhoneReportCache:
    """The built payloads, kept in memory and on disk, built off the listener's request path.

    A cache is one listener's (like `IdealCache`): `status()` answers from memory or from the
    cache folder, and a miss puts the drive on a one-worker queue. The worker thread is started by
    the first miss and named `simcoach-screen-report`; a listener that is never asked for a report
    starts no thread at all, which is what keeps the listener's own thread count unchanged.
    """

    def __init__(self, *, sessions_dir: str | Path | None = None,
                 directory: str | Path | None = None,
                 build: Callable[..., dict[str, Any]] | None = None,
                 own_process: bool = False) -> None:
        #: `own_process` is the app's own listener (`core.second_screen.start`): the payload is built
        #: outside the window that records. A test or a script has nothing to protect.
        self._sessions_dir = Path(sessions_dir) if sessions_dir is not None else None
        self._directory = Path(directory) if directory is not None else None
        self._build = build or globals()["build_elsewhere" if own_process else "build"]
        self._memory = memory.ByteCache("phone-report")
        #: key -> (the sentence, when it was said): `RETRY_S` later the next request tries again
        self._errors: dict[str, tuple[str, float]] = {}
        self._pool: tuple[str, float] | None = None
        self._pending: set[str] = set()
        self._lock = threading.Lock()
        self._queue: "queue.Queue[tuple[str, Path, int | None] | None] | None" = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        #: How many builds this cache has finished and kept — the number a test counts to prove a
        #: second request is served from memory rather than built again.
        self.builds = 0
        self._recent: list[dict[str, Any]] | None = None
        self._recent_at = 0.0

    # -- where it keeps things -----------------------------------------------------------------
    def directory(self) -> Path:
        if self._directory is not None:
            return self._directory
        return state.cache_directory(CACHE_DIRECTORY)

    def sessions_folder(self) -> Path:
        if self._sessions_dir is not None:
            return self._sessions_dir
        from core import serve

        return serve.SESSIONS_DIR

    def recent(self, *, ttl: float = 5.0, limit: int = RECENT_DRIVES) -> list[dict[str, Any]]:
        """The newest finished drives for the page's links, re-read at most every `ttl` seconds."""
        now = time.monotonic()
        with self._lock:
            if self._recent is not None and now - self._recent_at < ttl:
                return list(self._recent)
        try:
            drives = recent_drives(self.sessions_folder(), limit=limit)
        except OSError:
            drives = []
        with self._lock:
            self._recent = drives
            self._recent_at = now
        return list(drives)

    def key(self, folder: str | Path, lap: int | None = None) -> str | None:
        digest = fingerprint(folder)
        if digest is None:
            return None
        return f"{digest}-{self._pool_digest()}-{'auto' if lap is None else int(lap)}"

    def _pool_digest(self) -> str:
        """`pool_fingerprint`, re-read at most every `POOL_TTL_S`: one request asks three times."""
        now = time.monotonic()
        with self._lock:
            if self._pool is not None and now - self._pool[1] < POOL_TTL_S:
                return self._pool[0]
        digest = pool_fingerprint(self.sessions_folder())
        with self._lock:
            self._pool = (digest, now)
        return digest

    # -- reading -------------------------------------------------------------------------------
    def lookup(self, folder: str | Path, lap: int | None = None) -> dict[str, Any] | None:
        """The payload from memory or from the cache folder, or `None`."""
        key = self.key(folder, lap)
        if key is None:
            return None
        with self._lock:
            held = self._memory.get(key)
        if held is not None:
            return held
        payload = self._read_disk(key, Path(folder))
        if payload is not None:
            with self._lock:
                self._memory[key] = payload
        return payload

    def _read_disk(self, key: str, folder: Path) -> dict[str, Any] | None:
        path = self.directory() / f"{key}.json"
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if not isinstance(data, dict) or data.get("v") != REPORT_VERSION:
            return None
        if data.get("session_id") != folder.name:
            return None
        return data

    def status(self, folder: str | Path, lap: int | None = None) -> tuple[dict[str, Any] | None, str]:
        """`(payload, "ready" | "building" | "failed")` — the one question the listener asks."""
        payload = self.lookup(folder, lap)
        if payload is not None:
            return payload, "ready"
        key = self.key(folder, lap)
        if key is None:
            return None, "failed"
        with self._lock:
            held = self._errors.get(key)
            if held is not None:
                if time.monotonic() - held[1] < RETRY_S:
                    return None, "failed"
                del self._errors[key]
            if key in self._pending:
                return None, "building"
            self._pending.add(key)
        self._enqueue(key, Path(folder), lap)
        return None, "building"

    def failure(self, folder: str | Path, lap: int | None = None) -> str | None:
        key = self.key(folder, lap)
        if key is None:
            return "this folder is not a drive this app can read"
        with self._lock:
            held = self._errors.get(key)
        return held[0] if held is not None else None

    # -- building ------------------------------------------------------------------------------
    def _enqueue(self, key: str, folder: Path, lap: int | None) -> None:
        with self._lock:
            if self._queue is None:
                self._queue = queue.Queue()
            if self._thread is None or not self._thread.is_alive():
                self._stop.clear()
                self._thread = threading.Thread(target=self._worker, name="simcoach-screen-report",
                                                daemon=True)
                self._thread.start()
            self._queue.put((key, folder, lap))

    def _worker(self) -> None:
        while not self._stop.is_set():
            with self._lock:
                work = self._queue
            if work is None:
                return
            try:
                item = work.get(timeout=0.2)
            except queue.Empty:
                continue
            if item is None:
                return
            key, folder, lap = item
            self._finish(key, folder, lap)

    def _finish(self, key: str, folder: Path, lap: int | None) -> None:
        try:
            payload = self._build(folder, sessions_dir=self.sessions_folder(), lap=lap)
        except Exception as exc:            # said on the page, never a dead worker
            with self._lock:
                self._errors[key] = (f"{type(exc).__name__}: {exc}", time.monotonic())
                self._pending.discard(key)
            return
        with self._lock:
            self._memory[key] = payload
            self._errors.pop(key, None)
            self._pending.discard(key)
        self.builds += 1
        self._write_disk(key, payload)

    def _write_disk(self, key: str, payload: dict[str, Any]) -> None:
        try:
            from core.session import write_json_atomic

            write_json_atomic(self.directory() / f"{key}.json", payload, durable=False)
            self._drop_old_files()
        except (OSError, TypeError, ValueError):
            pass                            # a cache that cannot be kept is a slower report, not a failed one

    def _drop_old_files(self) -> None:
        """Keep the `KEPT_FILES` newest payloads of this cache folder; the rest can never be asked for."""
        files = sorted(self.directory().glob("*.json"), key=lambda path: path.stat().st_mtime_ns,
                       reverse=True)
        for path in files[KEPT_FILES:]:
            path.unlink(missing_ok=True)

    def build_now(self, folder: str | Path, lap: int | None = None) -> dict[str, Any]:
        """Build and keep a payload in the caller's own thread (tests and tools)."""
        folder = Path(folder)
        key = self.key(folder, lap)
        payload = self._build(folder, sessions_dir=self.sessions_folder(), lap=lap)
        if key is not None:
            with self._lock:
                self._memory[key] = payload
                self._pending.discard(key)
            self.builds += 1
            self._write_disk(key, payload)
        return payload

    def wait(self, folder: str | Path, lap: int | None = None, *, timeout: float = 30.0
             ) -> dict[str, Any] | None:
        """Wait for a scheduled build to finish and return its payload (or `None` on failure)."""
        key = self.key(folder, lap)
        if key is None:
            return None
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            payload = self.lookup(folder, lap)
            if payload is not None:
                return payload
            with self._lock:
                if key not in self._pending:
                    return None
            time.sleep(0.01)
        return None

    def stop(self) -> None:
        self._stop.set()
        with self._lock:
            work, thread = self._queue, self._thread
        if work is not None:
            try:
                work.put_nowait(None)
            except Exception:
                pass
        if thread is not None and thread.is_alive():
            thread.join(timeout=0.5)
        with self._lock:
            self._thread = None
            self._queue = None
