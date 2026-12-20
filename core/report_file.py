"""The drive report as one offline HTML file.

One click on the Report tab (`core.serve.session_report_file_route`) or on the phone report
(`core.second_screen`) saves a drive's report as a single self-contained `.html` file: inline CSS,
inline SVG, no external URL and no network, so it opens offline on any phone or computer from the
file alone. The page is the phone report's own (`core.phone_report.render(..., standalone=True)`):
the same payload, the same builders (`analysis.report`, `analysis.tips`, `core.phone_report`) and
so the same numbers as the Report tab. What the saved copy changes is only what a file cannot do:
the links to the server are taken out, the `other drives` list is left out, the title names the
drive, and one sentence says which drive and lap the file is.

Nothing is sent anywhere: the app builds the text and hands it to the browser to save, and the
driver keeps or shares the file. The file is never written into a drive's folder.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from core import phone_report

#: The start of the name the browser saves the file under; the drive and lap follow it.
FILE_PREFIX = "sim-coach-report"

#: Everything a file name in a `Content-Disposition` header may hold, and nothing else.
_UNSAFE = re.compile(r"[^A-Za-z0-9._-]+")


def filename(payload: dict[str, Any]) -> str:
    """`sim-coach-report-<drive>[-lap-<n>].html` — one plain ASCII name for the saved file.

    The drive is the folder's own name (`session_id`), which is its identity on disk, and the lap
    is the one whose corners the file shows when there is one.
    """
    drive = _UNSAFE.sub("-", str(payload.get("session_id") or "drive")).strip("-") or "drive"
    name = f"{FILE_PREFIX}-{drive}"
    chosen = (payload.get("corners") or {}).get("lap")
    if isinstance(chosen, int) and not isinstance(chosen, bool):
        name += f"-lap-{chosen}"
    return name + ".html"


def page(payload: dict[str, Any]) -> str:
    """The one self-contained HTML file for one built phone-report payload."""
    return phone_report.render(payload, standalone=True)


def build(folder: str | Path, *, sessions_dir: str | Path | None = None,
          lap: int | None = None) -> tuple[str, str]:
    """`(the file's text, the file's name)` for one drive, built in the caller's own process.

    The app's own window goes through `core.phone_report.build_elsewhere` instead, so a cold ideal
    lap is summed in a process of its own and never in the window that records.
    """
    payload = phone_report.build(folder, sessions_dir=sessions_dir, lap=lap)
    return page(payload), filename(payload)


def refusal_page(sentence: str) -> str:
    """The page shown when the file could not be built: one sentence, never an empty download."""
    return phone_report.render_notice("drive report", str(sentence))
