"""What a page may say, and what a path on it is — the check `test_g8_leftover` and G19 use.

The rig check of v0.3.9 (§2 B) found the old check too strict for the driver's own pages. It took
`km/h`, `x/z` and `y/z` out of the text and then counted **every** `/` that was left, so

* `7 deg/s less yaw` — the sentence `analysis/mistakes.py` writes for an understeering corner — and
* `invalid – warm-up / out-lap` — the label `laps/classify.py` gives the lap after a restart —

were read as file paths, and the word `session.json` in the damaged-stream note was read as one too.
Checked by hand on the rig: there is no drive letter, backslash, path or `EmptyLap` on any
page of any of the 17 drives. A check that fails on a unit proves nothing about paths, so this one
looks for what a path *is*:

=========================  ===========================================================
evidence                   an example the check fails on
=========================  ===========================================================
a drive letter             ``D:\\sim-coach\\sessions\\x``, ``D:/sim-coach/sessions/x``
a backslash                ``laps\\lap_001.csv`` — Windows writes no other backslash
an absolute POSIX path     ``/opt/mathlib/Mathlib/Data.lean``
a file name                ``lap_011.csv``, ``session.json``, ``raw.csv.gz``
a folder of the app        ``sessions/x``, ``laps/lap``, ``ui/dist``
two or more slashes        ``api/session/2026-11-29_1604``
anything else joined       ``Nordschleife_2025/24hr``
=========================  ===========================================================

and it passes the two things a page legitimately contains: a bare `/` between two words
(``warm-up / out-lap``) and a short unit (``km/h``, ``deg/s``, ``x/z``, ``m/s``, ``24/7``).

Where the line is drawn, and why: everything a Windows machine writes carries a drive letter or a
backslash, and everything the app itself writes carries a file extension or one of its own folder
names — so the check keeps its teeth where a path could really leak (the `EmptyLap:` message with a
full path in it was the defect this check exists for). What is left of a slash is prose: a relative
path of two ordinary words and nothing else (``home/driver``) reads as prose here. The app never
writes one, and `test_g19_page_paths.py` pins the strings on both sides of that line.
"""

from __future__ import annotations

import re
from html.parser import HTMLParser


# ------------------------------------------------------------------- the page as a browser draws it
class _Visible(HTMLParser):
    """The text a browser draws: no tags, no attributes (so no `href`), no scripts, no styles."""

    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self._skip += 1

    def handle_endtag(self, tag):
        if tag in ("script", "style") and self._skip:
            self._skip -= 1

    def handle_data(self, data):
        if not self._skip:
            self.parts.append(data)


def visible_text(html: str) -> str:
    parser = _Visible()
    parser.feed(html)
    return " ".join(" ".join(parser.parts).split())


# ------------------------------------------------------------------------------- what a path is
#: A Windows path starts with a drive letter; nothing else on a page does.
DRIVE_LETTER = re.compile(r"[A-Za-z]:[\\/]")

#: Windows writes no other backslash, and the app never puts one on a page.
BACKSLASH = re.compile(r"\\")

#: A name that ends in an extension the app or the drive uses (`lap_011.csv`, `session.json`).
FILE_NAME = re.compile(r"\S+\.(?:csv|json|gz|zip|log|py|txt|md|ini|bat|dll|exe|lean)\b")

#: The reader's exception class: its message carries the path (`EmptyLap: D:\…\lap_011.csv: …`).
EXCEPTION = re.compile(r"\b(?:EmptyLap|StreamDamageError|ValueError|KeyError|OSError|IndexError"
                       r"|PermissionError)\b")

#: The folders the app itself reads and writes: a token joined to one of them is a path.
APP_FOLDERS = frozenset({"sessions", "laps", "exports", "analysis", "core", "tests", "ui", "docs",
                         "fixtures", "ingest", "coach", "simhub", "ideal", "sim-coach"})

#: A unit: two short parts, letters and digits, at most one dash each — `km/h`, `deg/s`, `x/z`,
#: `24/7`, and (unspaced) `warm-up/out-lap`. No dot, no underscore: a file name never matches.
UNIT = re.compile(r"^[A-Za-z0-9]{1,6}(?:-[A-Za-z0-9]{1,6})?/[A-Za-z0-9]{1,6}(?:-[A-Za-z0-9]{1,6})?$")

#: The punctuation a sentence puts around a word: `(km/h)`, `deg/s.`, `"—laps/lap_001.csv"`.
_EDGES = "()[]{}<>,;:!?\"'"


def _bare(token: str) -> str:
    """The token without the punctuation around it, and without one closing full stop."""
    token = token.strip(_EDGES)
    return token[:-1] if token.endswith(".") else token


def path_kind(token: str) -> str | None:
    """What kind of path this token is, or `None` when it is prose (a unit, or a bare `/`).

    The kinds are the rows of the table in this module's docstring, most specific first, so a
    failure says which one it caught rather than just "a slash".
    """
    core = _bare(token)
    if not core or core == "/":
        return None                        # `warm-up / out-lap`: a separator between two words
    if DRIVE_LETTER.match(core):
        return "drive letter"
    if "\\" in core:
        return "backslash"
    if core.startswith("/"):
        return "absolute path"
    if core.count("/") > 1:
        return "two slashes"
    if FILE_NAME.fullmatch(core):
        return "file name"                 # `laps/lap_001.csv`, `raw.csv.gz`
    if "/" not in core:
        return None                        # a plain word: a folder name on its own is not a path
    left, _, right = core.partition("/")
    if left.lower() in APP_FOLDERS or right.lower() in APP_FOLDERS:
        return "folder of the app"         # `sessions/x`, `ui/dist`, `laps/lap`
    if UNIT.match(core):
        return None                        # a unit: `deg/s`, `km/h`, `x/z`
    return "slash joined"                  # `Nordschleife_2025/24hr`: joined, and not a unit


def path_evidence(text: str) -> dict[str, list[str]]:
    """Everything in `text` that names a file, grouped by the kind of path it is.

    Every kind is reported, not just the first, so a failure shows what the page actually said. The
    dict is empty for prose, which is why `test_g19_page_paths.py` can assert `== {}` on a unit.
    """
    found: dict[str, list[str]] = {}

    def note(kind: str, hits: list[str]) -> None:
        if hits:
            found.setdefault(kind, []).extend(hits)

    note("drive letter", DRIVE_LETTER.findall(text))
    note("backslash", BACKSLASH.findall(text))
    note("exception", EXCEPTION.findall(text))
    for token in text.split():
        kind = path_kind(token)
        if kind:
            note(kind, [_bare(token)])
    return found


def assert_no_paths(text: str, where: str) -> None:
    """Fail with the kind of path and the words found, never with a bare "a slash is on the page"."""
    for kind, hits in path_evidence(text).items():
        assert not hits, (where, kind, hits[:3])
