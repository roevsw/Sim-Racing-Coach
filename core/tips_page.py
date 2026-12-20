"""The phone page for a finished drive's tips: CONTRACT §8's sentences, and one corner pick.

Served by the second-screen listener (`core/second_screen.py`, `/tips`) from the drive's stored
report — read-only like every other GET there, small enough for a 375 px phone, and in the app's
three colour modes (`theme-white`, `theme-grey`, `theme-dark`, remembered under the same
`simcoach.theme` key the app's own pages use). No external asset, no polling and no script beyond
the colour-mode line: the page is one answer and nothing on it asks the PC for anything again.

Every word comes from the stored report and is escaped before it reaches the markup. A drive whose
report is not ready says so (`ready: False`); a corner whose evidence is thin shows no sentence.
"""

from __future__ import annotations

import html
from typing import Any, Mapping, Sequence


def _e(value: Any) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def lap_text(laps: Sequence[Any]) -> str:
    """`lap 6` / `laps 5, 6` — the laps a tip rests on, as the page prints them."""
    numbers = sorted({int(n) for n in laps})
    if not numbers:
        return ""
    return ("lap " if len(numbers) == 1 else "laps ") + ", ".join(str(n) for n in numbers)


def _seconds(value: Any) -> str:
    try:
        return f"{float(value):.2f} s"
    except (TypeError, ValueError):
        return ""


def _drives_line(payload: Mapping[str, Any]) -> str:
    parts = [str(payload.get("track") or "").strip()]
    layout = str(payload.get("layout") or "").strip()
    if layout:
        parts.append(layout)
    text = " ".join(part for part in parts if part)
    car = str(payload.get("car") or "").strip()
    date = str(payload.get("date_utc") or "").strip()
    if car:
        text = f"{text} · {car}" if text else car
    if date:
        text = f"{text} · {date}" if text else date
    return text


def _css() -> str:
    """One column, large tap targets, no `:hover` (a phone reports a tap as a hover)."""
    return """
 :root { --bg: #fff; --fg: #1d1d1f; --muted: #6b6b70; --border: #e6e6ea;
         --panel: #fff; --input: #fafafa; --bad: #b3261e; --sel: #1d4ed8; --sel-bg: #eef2ff; }
 html.theme-grey { --bg: #f2f2f4; --fg: #1d1d1f; --muted: #5c5c62; --border: #d8d8de;
                   --panel: #fbfbfc; --input: #ececef; --bad: #a51d17; --sel: #1d4ed8;
                   --sel-bg: #e6ecfd; }
 html.theme-dark { --bg: #16171a; --fg: #e8e8ec; --muted: #a0a0aa; --border: #33343a;
                   --panel: #1f2024; --input: #26272c; --bad: #ff8a80; --sel: #7aa2ff;
                   --sel-bg: #263149; }
 * { box-sizing: border-box; }
 html, body { margin: 0; padding: 0; background: var(--bg); color: var(--fg); }
 body { font: 16px/1.45 system-ui, -apple-system, "Segoe UI", sans-serif;
        max-width: 34rem; margin: 0 auto; padding: .9rem .9rem 2rem; }
 h1 { font-size: 1.25rem; margin: 0 0 .15rem; }
 h2 { font-size: .78rem; text-transform: uppercase; letter-spacing: .07em;
      color: var(--muted); margin: 1.4rem 0 .5rem; font-weight: 600; }
 p { margin: 0 0 .4rem; }
 a { color: var(--sel); }
 .muted { color: var(--muted); font-weight: 400; }
 .note { border: 1px solid var(--border); border-radius: .6rem; padding: .7rem .8rem;
         background: var(--panel); }
 ol.tips { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column;
           gap: .6rem; }
 ol.tips li { border: 1px solid var(--border); border-radius: .6rem; padding: .7rem .8rem;
              background: var(--panel); }
 .rank { color: var(--muted); font-size: .8rem; font-weight: 600; }
 .action { font-size: 1.08rem; font-weight: 600; margin: .1rem 0 .25rem; }
 .meta { color: var(--muted); font-size: .88rem; font-variant-numeric: tabular-nums; }
 form.pick { display: flex; flex-direction: column; gap: .45rem; }
 form.pick label { font-size: .9rem; color: var(--muted); }
 .row { display: flex; gap: .5rem; }
 select { flex: 1 1 auto; min-width: 0; font: inherit; padding: .5rem .55rem;
          border: 1px solid var(--border); border-radius: .5rem; background: var(--input);
          color: var(--fg); }
 button { flex: none; font: inherit; font-weight: 600; padding: .5rem .9rem; min-height: 2.6rem;
          border: 1px solid var(--border); border-radius: .5rem; background: var(--input);
          color: var(--fg); }
 #corner-tip { border-left: 3px solid var(--sel); padding: .35rem .6rem; margin: .7rem 0 0;
               background: var(--sel-bg); border-radius: 0 .4rem .4rem 0; }
 details { margin-top: 1.2rem; }
 details summary { cursor: pointer; color: var(--muted); font-size: .9rem; }
 details ul { list-style: none; padding: 0; margin: .5rem 0 0; display: flex;
              flex-direction: column; gap: .35rem; }
 details li a { display: block; padding: .45rem .55rem; border: 1px solid var(--border);
                border-radius: .45rem; text-decoration: none; word-break: break-word; }
 footer { margin-top: 1.6rem; padding-top: .7rem; border-top: 1px solid var(--border);
          font-size: .85rem; color: var(--muted); }
 /* the three mode squares, as the app's own pages carry them */
 .themes { position: fixed; top: .7rem; right: .8rem; display: flex; gap: .35rem; z-index: 50; }
 .themes button { width: 1.3rem; height: 1.3rem; padding: 0; border-radius: 3px; min-height: 0;
                  border: 1px solid var(--muted); }
 .themes button.on { outline: 2px solid var(--sel); outline-offset: 1px; }
 .themes button.t-white { background: #fff; }
 .themes button.t-grey { background: #d9d9de; }
 .themes button.t-dark { background: #16171a; }
"""


def _theme_script() -> str:
    """The three mode squares: the same `simcoach.theme` choice the app's own pages remember."""
    return """
(function () {
  var buttons = document.querySelectorAll('.themes button');
  function mark(mode) {
    for (var i = 0; i < buttons.length; i += 1) {
      var on = buttons[i].getAttribute('data-theme') === mode;
      buttons[i].className = (on ? 'on ' : '') + buttons[i].className.replace(/\bon\b/g, '').trim();
    }
  }
  var current = 'white';
  try { current = localStorage.getItem('simcoach.theme') || 'white'; } catch (error) {}
  mark(current);
  for (var i = 0; i < buttons.length; i += 1) {
    buttons[i].addEventListener('click', function (event) {
      var mode = event.currentTarget.getAttribute('data-theme');
      document.documentElement.className = 'theme-' + mode;
      try { localStorage.setItem('simcoach.theme', mode); } catch (error) {}
      mark(mode);
    });
  }
})();
"""


def render(payload: Mapping[str, Any], *, token: str,
           sessions: Sequence[Mapping[str, Any]] = (), report_href: str = "") -> str:
    """The whole `/tips` page for one drive's payload (`analysis.tips.drive_tips`).

    `token` is put back into the links and the form so every navigation keeps the pairing;
    `sessions` is the newest-drives list for the fold-out at the foot; `report_href` is the full
    drive report's address when the listener serves one, and nothing when it does not.
    """
    token_q = _e(token)
    session_id = str(payload.get("session_id") or "")
    session_q = _e(session_id)
    title = "Sim Coach · tips"
    lines = [
        "<!doctype html>",
        '<html lang="en"><head><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        f"<title>{title}</title>",
        "<script>try { document.documentElement.className = 'theme-' + "
        "(localStorage.getItem('simcoach.theme') || 'white'); } catch (error) {}</script>",
        f"<style>{_css()}</style></head><body>",
        '<div class="themes" role="group" aria-label="colour mode">'
        '<button class="t-white" data-theme="white" title="white"></button>'
        '<button class="t-grey" data-theme="grey" title="light grey"></button>'
        '<button class="t-dark" data-theme="dark" title="dark"></button></div>',
        "<header><h1>Tips</h1>",
    ]
    where = _drives_line(payload)
    if where:
        lines.append(f'<p class="muted">{_e(where)}</p>')
    if report_href:
        lines.append(f'<p><a href="{_e(report_href)}">the full drive report</a></p>')
    lines.append("</header><main>")
    if not payload.get("ready"):
        note = (str(payload.get("note") or "").strip()
                or "the drive's report is not ready yet")
        if session_id:
            lines.append(f'<p class="note">{_e(note)}. Sim Coach prepares a drive&rsquo;s report in '
                         "the background after it is recorded; open this page again in a moment.</p>")
        else:
            lines.append('<p class="note">No finished drive yet. Record a drive on the PC, then '
                         "open this page again.</p>")
    else:
        tips = list(payload.get("tips") or [])
        lines.append("<h2>What to work on</h2>")
        if tips:
            lines.append('<ol class="tips">')
            for tip in tips:
                laps = lap_text(tip.get("laps") or [])
                meta = " · ".join(part for part in (_seconds(tip.get("time_value_s")), laps) if part)
                lines.append(
                    f'<li><p class="rank">{int(tip.get("rank") or 0)}</p>'
                    f'<p class="action">{_e(tip.get("action"))}</p>'
                    f'<p class="meta">{_e(meta)}</p></li>')
            lines.append("</ol>")
        else:
            lines.append('<p class="muted">No clear mistake to name in this drive.</p>')
        skipped = [str(item) for item in (payload.get("unsupported") or []) if str(item).strip()]
        if skipped:
            lines.append(f'<p class="muted">{_e("; ".join(skipped))}</p>')
        corners = list(payload.get("corners") or [])
        picked = payload.get("corner") or None
        if corners:
            picked_value = "" if not picked else str(picked.get("picked") or "")
            lines.append("<h2>One corner</h2>")
            lines.append('<form method="get" action="/tips" class="pick">')
            lines.append(f'<input type="hidden" name="t" value="{token_q}">')
            if session_id:
                lines.append(f'<input type="hidden" name="session" value="{session_q}">')
            lines.append('<label for="corner">Pick a corner for one sentence</label>'
                         '<div class="row"><select id="corner" name="corner">'
                         '<option value="">—</option>')
            for corner in corners:
                number = str(corner.get("number"))
                selected = " selected" if number == picked_value else ""
                lines.append(f'<option value="{_e(number)}"{selected}>{_e(number)} · '
                             f'{_e(corner.get("label"))}</option>')
            lines.append('</select><button type="submit">Show</button></div></form>')
            if picked:
                sentence = picked.get("sentence")
                known = any(str(c.get("number")) == str(picked.get("picked")) for c in corners)
                if not known:
                    lines.append(f'<p id="corner-tip" class="muted">There is no corner '
                                 f'{_e(picked.get("picked"))} in this drive.</p>')
                elif sentence:
                    tip = picked.get("tip") or {}
                    laps = lap_text(tip.get("laps") or [])
                    meta = " · ".join(part for part in (_seconds(tip.get("time_value_s")), laps) if part)
                    lines.append(f'<p id="corner-tip"><b>{_e(tip.get("corner_label") or "")}</b> '
                                 f'{_e(sentence)} <span class="meta">{_e(meta)}</span></p>')
                else:
                    lines.append('<p id="corner-tip" class="muted">Nothing clear at this corner '
                                 'in this drive.</p>')
    others = [item for item in sessions if str(item.get("session_id") or "") != session_id]
    if others:
        lines.append('<details><summary>other drives</summary><ul>')
        for item in others:
            sid = str(item.get("session_id") or "")
            label = _drives_line(item) or sid
            lines.append(f'<li><a href="/tips?t={token_q}&amp;session={_e(sid)}">{_e(label)}</a></li>')
        lines.append("</ul></details>")
    lines.append('<footer><a href="/live?t=' + token_q + '">live</a> · '
                 '<a href="/pair?t=' + token_q + '">pairing</a> · read-only, served by Sim Coach '
                 "on this PC.</footer>")
    lines.append("</main>")
    lines.append("<script>" + _theme_script() + "</script>")
    lines.append("</body></html>")
    return "\n".join(lines) + "\n"
