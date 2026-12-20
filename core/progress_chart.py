"""The progress table drawn as a chart: best lap over time, one line per set of conditions.

The Session tab's Progress panel is a table of every drive of one car, track and layout in the
sessions folder, oldest first (`analysis.series.progress_series`, graph 11). This module draws the
same rows as one inline SVG chart and leaves the table exactly where it is.

**One source of numbers.** Nothing here measures a lap or folds a drive: the caller hands over the
dict `progress_series` already returned — its `x` values are the rows, its `best lap` column is the
lap time, and each mark carries the row's `date_utc`, `condition_key`, `lap`, `laps` and `source`.
So the chart and the table above it cannot disagree: one row of the table is one dot on the chart,
at the same time to the millisecond.

**Conditions kept apart.** Every dot belongs to the condition key of its own best lap, from
`laps.pb.condition_key` (`dry/cold`, `wet/mild`, `unknown` — the contract's comparison key,
Appendix C). A line joins only dots with the same key, so a wet lap never pulls the dry trend, and
a condition with one drive is a single dot and no line. The colour is the weather label and the dash
is the temperature band; the legend names the full key and counts the drives behind it.

**Three colour modes.** Every colour is one of the page's own variables (`--fg`, `--muted`,
`--grid`, `--axis`, `--panel`, `--sel`, `--s-purple`, `--s-green`, `--s-yellow`), which
`core.serve._page` redefines for white, grey and dark. Nothing here names a colour for one mode, so
the chart follows the colour squares with no redrawing script.

**Switchable off.** A checkbox in the panel hides the drawing — not the table above it — and
remembers the choice in the browser's `localStorage` under `simcoach.progress_chart`, the way the
live page keeps its hidden elements (`core.live_page`). A page whose script never ran shows the
chart.

**No date, no guessed time.** A row whose `date_utc` cannot be read is not placed at an invented
moment: the caption names it and it stays in the table. A page whose drives have no readable date at
all gets no chart panel (§13 D3).

**Cost.** No file is opened and no folder is walked here: the caller passes the dict
`core.serve_tabs._series_cached` already holds, and this module makes one pass over the rows.
"""

from __future__ import annotations

import datetime
import html
import math
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

from laps.pb import _clock, _short_date

#: The drawing area in SVG user units. 900 x 300 is about the width of the page's column
#: (62rem), so the 11 px tick labels print at their own size on a desktop window.
WIDTH = 900
HEIGHT = 300
LEFT = 72
RIGHT = 20
TOP = 24
BOTTOM = 34
PLOT_W = WIDTH - LEFT - RIGHT
PLOT_H = HEIGHT - TOP - BOTTOM
#: The first and last drive sit this far inside the plot, so their dots clear the axis lines.
X_INSET = 14.0
X_LEFT = LEFT + X_INSET
X_RIGHT = LEFT + PLOT_W - X_INSET

#: localStorage key the switch remembers its answer under. One key for every drive: the chart is
#: one choice, like the theme and the motion switch, not a per-drive filter.
SWITCH_KEY = "simcoach.progress_chart"

#: Stroke colour per weather label, from the page's own colour variables (redefined per theme).
WEATHER_COLOURS: dict[str, str] = {
    "dry": "var(--sel)",
    "damp": "var(--s-green)",
    "wet": "var(--s-purple)",
    "snow": "var(--axis)",
    "mixed": "var(--s-yellow)",
    "unknown": "var(--muted)",
}

#: Dash pattern per temperature band, so two condition keys of one weather (`dry/cold`,
#: `dry/mild`) stay two lines. `cold` and no band are solid.
BAND_DASHES: dict[str, str] = {
    "cold": "",
    "cool": "9 4",
    "mild": "3 3",
    "hot": "10 3 2 3",
}

#: The candidate tick steps for the lap-time axis, in seconds.
_STEPS = (0.05, 0.1, 0.2, 0.25, 0.5, 1.0, 2.0, 5.0, 10.0, 15.0, 30.0, 60.0, 120.0, 300.0,
          600.0, 1200.0)


def _esc(value: object) -> str:
    return html.escape(str(value if value is not None else ""), quote=True)


def condition_style(key: str) -> tuple[str, str]:
    """The stroke colour and dash pattern for one condition key (`label` or `label/temp_band`).

    An unknown label is the absence of a measurement (a SimHub window states no weather), so it is
    drawn muted and dashed; any label this module has never seen still gets a colour (`--fg`) and a
    line rather than being dropped.
    """
    label, _, band = str(key or "").partition("/")
    label = label or "unknown"
    colour = WEATHER_COLOURS.get(label, "var(--fg)")
    if band:
        dash = BAND_DASHES.get(band, "")
    else:
        dash = "5 3" if label == "unknown" else ""
    return colour, dash


def _stamp(date_utc: object) -> datetime.datetime | None:
    """`date_utc` as a moment, or `None` when it is absent or cannot be read (never guessed)."""
    text = str(date_utc or "").strip()
    if not text:
        return None
    try:
        return datetime.datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None


@dataclass(frozen=True, slots=True)
class Row:
    """One drive of the progress table, as the chart draws it."""

    session: str
    date_utc: str | None
    moment: datetime.datetime | None
    time_s: float
    laps: int | None
    lap: int | None
    condition: str
    source: str | None
    merged: bool


def rows(data: Mapping[str, Any] | None) -> list[Row]:
    """The progress series as rows, in the order the table prints them (oldest first).

    The numbers are read from `x.values` and the `best lap` / `laps driven` columns, and the date,
    conditions and lap number from the marks `progress_series` puts beside them. A row without a
    readable lap time is left out (the table prints `—` for such a row, and a chart has nowhere to
    put it).
    """
    if not data or not data.get("available"):
        return []
    names = list(((data.get("x") or {}).get("values")) or [])
    columns = {str(entry.get("label")): list(entry.get("values") or [])
               for entry in (data.get("series") or []) if isinstance(entry, Mapping)}
    best = columns.get("best lap") or []
    driven = columns.get("laps driven") or []
    marks = {str(mark.get("session")): mark for mark in (data.get("marks") or [])
             if isinstance(mark, Mapping) and mark.get("session")}
    out: list[Row] = []
    for index, name in enumerate(names):
        time_s = best[index] if index < len(best) else None
        try:
            time_value = float(time_s)
        except (TypeError, ValueError):
            continue
        if time_value != time_value or time_value <= 0:
            continue
        mark = marks.get(str(name)) or {}
        conditions = mark.get("conditions")
        key = str(mark.get("condition_key") or "")
        if not key:
            key = str(conditions.get("label") or "unknown") if isinstance(conditions, Mapping) \
                else "unknown"
        laps = driven[index] if index < len(driven) else mark.get("laps")
        try:
            lap_number = int(mark["lap"]) if mark.get("lap") is not None else None
        except (TypeError, ValueError):
            lap_number = None
        out.append(Row(
            session=str(name),
            date_utc=str(mark["date_utc"]) if mark.get("date_utc") else None,
            moment=_stamp(mark.get("date_utc")),
            time_s=round(time_value, 4),
            laps=int(laps) if isinstance(laps, (int, float)) else None,
            lap=lap_number,
            condition=key,
            source=str(mark["source"]) if mark.get("source") else None,
            merged=bool(mark.get("merged")),
        ))
    return out


def _nice_step(span: float, target: int = 4) -> float:
    """The smallest candidate tick step that puts at most `target` intervals across `span`."""
    raw = span / max(target, 1)
    for step in _STEPS:
        if step >= raw:
            return step
    return _STEPS[-1]


def _y_axis(times: Sequence[float]) -> tuple[float, float, list[float]]:
    """The lap-time axis: its padded bounds and the tick values inside them, all on one step."""
    lo, hi = min(times), max(times)
    pad = max((hi - lo) * 0.12, 0.05)
    step = _nice_step(hi - lo + 2 * pad, 4)
    y_lo = math.floor((lo - pad) / step) * step
    y_hi = math.ceil((hi + pad) / step) * step
    if y_hi <= y_lo:
        y_hi = y_lo + step
    ticks: list[float] = []
    value = y_lo
    while value <= y_hi + step * 1e-9:
        ticks.append(round(value, 6))
        value += step
    return y_lo, y_hi, ticks


def _date_label(moment: datetime.datetime, with_time: bool) -> str:
    """`1 Dec 2026` or `1 Dec 19:55` — portable on Windows (no glibc `%-d`)."""
    if with_time:
        return _short_date(moment.isoformat())
    return f"{moment.day} {moment:%b %Y}"


def _tooltip(row: Row) -> str:
    """One line for the native tooltip of a dot: what the row is, in the table's own numbers."""
    parts = [_short_date(row.date_utc), _clock(row.time_s)]
    if row.lap:
        parts.append(f"lap {row.lap}")
    if row.laps is not None:
        parts.append(f"{row.laps} laps")
    parts.append(row.condition)
    if row.source:
        parts.append(row.source)
    if row.merged:
        parts.append("one drive, two recordings")
    parts.append(row.session)
    return " · ".join(parts)


def _by_condition(points: Sequence[Row]) -> list[tuple[str, list[Row]]]:
    """The dated rows grouped by condition key, each group oldest first, keys in first-seen order."""
    dated = [row for row in points if row.moment is not None]
    order: list[str] = []
    groups: dict[str, list[Row]] = {}
    for row in sorted(dated, key=lambda item: (item.moment, item.session)):
        if row.condition not in groups:
            order.append(row.condition)
            groups[row.condition] = []
        groups[row.condition].append(row)
    return [(key, groups[key]) for key in order]


def _svg(dated: Sequence[Row]) -> str:
    """The inline SVG chart for the dated rows: axes, one line per condition, one dot per drive."""
    if not dated:
        return ""
    ordered = sorted(dated, key=lambda item: (item.moment or datetime.datetime.min, item.session))
    times = [row.time_s for row in ordered]
    first_moment = ordered[0].moment
    last_moment = ordered[-1].moment
    assert first_moment is not None and last_moment is not None
    t0 = first_moment.timestamp()
    t1 = last_moment.timestamp()
    span = t1 - t0
    y_lo, y_hi, ticks = _y_axis(times)

    def x_of(row: Row) -> float:
        moment = row.moment
        assert moment is not None
        if span <= 0:
            return LEFT + PLOT_W / 2.0
        return X_LEFT + (moment.timestamp() - t0) / span * (X_RIGHT - X_LEFT)

    def y_of(value: float) -> float:
        return TOP + (1.0 - (value - y_lo) / (y_hi - y_lo)) * PLOT_H

    parts: list[str] = [
        f"<svg id='progresschart-svg' class='pchart' viewBox='0 0 {WIDTH} {HEIGHT}' "
        "role='img' aria-label='best lap over time, one line per set of conditions' "
        "style='width:100%;height:auto;display:block;border:1px solid var(--border);"
        "border-radius:8px;background:var(--plot, var(--panel))'>",
        f"<text x='{LEFT}' y='14' style='font-size:10px;font-family:system-ui,sans-serif;"
        "fill:var(--muted)'>best lap</text>",
    ]
    # The grid and its labels: lap times on the left, dates along the bottom.
    for value in ticks:
        y = y_of(value)
        parts.append(f"<line x1='{LEFT}' y1='{y:.1f}' x2='{LEFT + PLOT_W}' y2='{y:.1f}' "
                     "style='stroke:var(--grid);stroke-width:1'/>")
        parts.append(f"<text x='{LEFT - 8}' y='{y + 4:.1f}' text-anchor='end' "
                     "style='font-size:11px;font-family:system-ui,sans-serif;fill:var(--muted)'>"
                     f"{_esc(_clock(value))}</text>")
    with_time = span < 2 * 24 * 3600
    if span <= 0:
        x_ticks = [(LEFT + PLOT_W / 2.0, first_moment)]
    else:
        x_ticks = [(X_LEFT + (X_RIGHT - X_LEFT) * index / 3.0,
                    datetime.datetime.fromtimestamp(t0 + span * index / 3.0,
                                                    tz=first_moment.tzinfo))
                   for index in range(4)]
    for index, (x, moment) in enumerate(x_ticks):
        anchor = "start" if (index == 0 and span > 0) else (
            "end" if (index == len(x_ticks) - 1 and span > 0) else "middle")
        parts.append(f"<line x1='{x:.1f}' y1='{TOP}' x2='{x:.1f}' y2='{TOP + PLOT_H}' "
                     "style='stroke:var(--grid);stroke-width:1'/>")
        parts.append(f"<text x='{x:.1f}' y='{HEIGHT - BOTTOM + 18}' text-anchor='{anchor}' "
                     "style='font-size:11px;font-family:system-ui,sans-serif;fill:var(--muted)'>"
                     f"{_esc(_date_label(moment, with_time))}</text>")
    parts.append(f"<line x1='{LEFT}' y1='{TOP + PLOT_H}' x2='{LEFT + PLOT_W}' "
                 f"y2='{TOP + PLOT_H}' style='stroke:var(--axis);stroke-width:1'/>")
    parts.append(f"<line x1='{LEFT}' y1='{TOP}' x2='{LEFT}' y2='{TOP + PLOT_H}' "
                 "style='stroke:var(--axis);stroke-width:1'/>")

    # The lines: one polyline per condition key, through its own drives only, oldest first.
    groups = _by_condition(ordered)
    for key, group in groups:
        if len(group) < 2:
            continue
        colour, dash = condition_style(key)
        path = " ".join(f"{x_of(row):.1f},{y_of(row.time_s):.1f}" for row in group)
        dash_attr = f";stroke-dasharray:{dash}" if dash else ""
        parts.append(f"<polyline fill='none' data-condition='{_esc(key)}' points='{path}' "
                     f"style='stroke:{colour};stroke-width:2{dash_attr};"
                     "stroke-linejoin:round;stroke-linecap:round'/>")

    # The dots, and the quickest lap's ring and time.
    fastest = min(ordered, key=lambda item: (item.time_s, item.session))
    for row in ordered:
        colour, _dash = condition_style(row.condition)
        cx, cy = x_of(row), y_of(row.time_s)
        radius = 5.0 if row is fastest else 3.5
        parts.append(
            f"<circle cx='{cx:.1f}' cy='{cy:.1f}' r='{radius}' "
            f"data-session='{_esc(row.session)}' data-time='{row.time_s:.3f}' "
            f"data-condition='{_esc(row.condition)}' "
            f"style='fill:{colour};stroke:var(--plot, var(--panel));stroke-width:1.2'>"
            f"<title>{_esc(_tooltip(row))}</title></circle>")
    fx, fy = x_of(fastest), y_of(fastest.time_s)
    parts.append(f"<circle cx='{fx:.1f}' cy='{fy:.1f}' r='8.5' fill='none' "
                 "style='stroke:var(--fg);stroke-width:1;opacity:.6'/>")
    label_x = min(max(fx, LEFT + 42.0), LEFT + PLOT_W - 42.0)
    label_y = fy - 12.0 if fy - 12.0 >= TOP + 12.0 else fy + 22.0
    parts.append(f"<text x='{label_x:.1f}' y='{label_y:.1f}' text-anchor='middle' "
                 "style='font-size:11px;font-family:system-ui,sans-serif;fill:var(--fg);"
                 "paint-order:stroke;stroke:var(--plot, var(--panel));stroke-width:4;stroke-linejoin:round'>"
                 f"★ {_esc(_clock(fastest.time_s))}</text>")
    parts.append("</svg>")
    return "".join(parts)


def svg(data: Mapping[str, Any] | None) -> str:
    """The inline SVG for a progress series, or `""` when no row has a readable date."""
    return _svg([row for row in rows(data) if row.moment is not None])


def legend(data: Mapping[str, Any] | None) -> str:
    """One swatch per condition key, in the order the lines were first drawn, with its drive count."""
    dated = [row for row in rows(data) if row.moment is not None]
    items: list[str] = []
    for key, group in _by_condition(dated):
        colour, dash = condition_style(key)
        dash_attr = f";stroke-dasharray:{dash}" if dash else ""
        items.append(
            f"<span class='pclegend' data-condition='{_esc(key)}' "
            "style='display:inline-block;margin-right:.9rem;white-space:nowrap'>"
            "<svg width='26' height='10' viewBox='0 0 26 10' aria-hidden='true' "
            "style='vertical-align:-1px'><line x1='1' y1='5' x2='25' y2='5' "
            f"style='stroke:{colour};stroke-width:2.2{dash_attr}'/></svg> "
            f"{_esc(key)} · {len(group)}</span>")
    return "".join(items)


def panel(data: Mapping[str, Any] | None) -> str:
    """The Progress chart panel: heading, switch, inline SVG, legend, notes and the switch script.

    Returns `""` when the table has no available series, or when no drive in it has a readable
    date (nothing to place on a time axis — §13 D3: the panel is left out, the table stays).
    """
    if not data or not data.get("available"):
        return ""
    points = rows(data)
    dated = [row for row in points if row.moment is not None]
    if not dated:
        return ""
    chart = _svg(dated)
    if not chart:
        return ""
    undated = [row.session for row in points if row.moment is None]
    notes = [str(note) for note in (data.get("notes") or []) if str(note).strip()]
    extra = ""
    if undated:
        extra += ("<p class='muted' style='font-size:.78rem;margin:.25rem 0'>"
                  f"{len(undated)} drive(s) have no readable date and are in the table only: "
                  f"{_esc(', '.join(undated))}.</p>")
    if notes:
        # one line for nearly every drive on a PC with SimHub: folded, as on the Career page
        extra += ("<details class='progressnotes'><summary class='muted' style='font-size:.78rem'>"
                  f"how the drives were counted ({len(notes)})</summary>"
                  + "".join(f"<p class='muted' style='font-size:.78rem;margin:.25rem 0'>{_esc(note)}</p>"
                            for note in notes) + "</details>")
    script = (
        "(function () {"
        f" var KEY = '{SWITCH_KEY}';"
        " var box = document.getElementById('progresschartswitch');"
        " var draw = document.getElementById('progresschartdraw');"
        " if (!box || !draw) return;"
        " function apply(on) { draw.hidden = !on; box.checked = on; }"
        " var stored = null;"
        " try { stored = localStorage.getItem(KEY); } catch (error) { stored = null; }"
        " apply(stored !== '0');"
        " box.addEventListener('change', function () {"
        " apply(box.checked);"
        " try { localStorage.setItem(KEY, box.checked ? '1' : '0'); } catch (error) {}"
        " });"
        "})();"
    )
    return (
        "<section id='progresschart'>"
        "<h3>Progress chart — best lap over time</h3>"
        "<p class='muted'>the table above drawn over time: one dot per drive, best lap up (faster "
        "is higher), date across; a line joins only drives in the same conditions, and a "
        "condition with one drive is a single dot. The quickest lap wears the ★.</p>"
        "<label class='pchartswitch' style='display:inline-block;margin:.1rem 0 .5rem;"
        "font-size:.8rem;color:var(--muted)'>"
        "<input type='checkbox' id='progresschartswitch' checked> show this chart</label>"
        "<div id='progresschartdraw'>"
        + chart
        + "<p class='pchartlegend' style='margin:.4rem 0 .2rem;font-size:.78rem;"
        "color:var(--fg)'>" + legend(data) + "</p>"
        + extra
        + "</div>"
        "<script>" + script + "</script>"
        "</section>"
    )
