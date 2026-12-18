"""Where the real drives are: `sessions/` on the rig, `.scratch/` on the development PC — one rule.

The rig check of v0.3.8 found the same folder in two places and the tests only knew one of them: the
driver's 17 drives sit in `D:\\sim-coach\\sessions\\` (the folder the app itself records into,
`core.session.sessions_dir()`), while the development PC carries copies of eight of them under
`.scratch/` (2.0 GB, none of them shipped). Every test that needed a recording looked under
`.scratch/` only, so on the rig it skipped ("the … recording is not on this PC") although the
drive was there — 78 skips, and the G16b and report-memory tests had therefore **never** run against
the driver's own drives.

So a test names the drive, never the place:

    from real_drives import drive, needs

    MONZA = drive("2026-11-29_2140_ams2_monza_formula-hitech-gen1-model3-low-d")

    @needs(MONZA, "the 28-lap Monza drive")
    def test_...(): ...

`drive(name)` returns the frozen copy `<repo>/.scratch/frozen/<name>` when there is one, then
`<repo>/sessions/<name>` — on the rig, the drive the driver drove — and otherwise the copy under
`.scratch/`, so the development PC tests the same bytes it always did.

**Why a frozen copy wins (rig 2026-12-18).** The drives in `sessions/` change under the tests: the driver
deletes laps, and the automatic clean-up (`core.thinning`) removes the invalid laps of every drive older
than six months. Deleting eight part laps on 2026-12-18 broke eight tests and skipped six, and the
clean-up would do the same to the 17 drives the tests name from 2027-05-29 (72 invalid laps in them). So
the rig keeps one fixed copy of **all** its drives in `.scratch/frozen/` (made 2026-12-18 from `sessions/`,
161 folders, local only, never recorded into or cleaned), and a test about one drive reads it there — with
its whole pool beside it, so `own` and `same_track` answer from the same drives as when the test was
written. Where there is no frozen copy (any other PC), the order below is the one it always was. The second argument on is only needed when an app folder carries a copy somewhere unusual;
`ROOTS` below is searched by default. A folder that is in neither place is a skip, and the marker
says so in one sentence naming both folders.

The one list of skips that remain expected on the rig, with the reason for each, is
`tests/SKIPS-ON-THE-RIG.md` next to this file.

A test about one drive asks for **that drive's folders**, never for the folder it sits in — on the
rig `sessions/` holds all 40 drives and `list_session_folders(<drive>.parent)` is every one of them
(G41, rig 2026-12-02: five tests did exactly that and got answers about a corpus they never asked
for):

    own(folder)          # the drive and the copies of it (one drive, two windows)
    same_track(folder)   # the car/track/layout family — the pool an ideal lap may add up

`own` is `laps.pb._same_drive`'s rule and `same_track` is `laps.pb.identity`'s; neither is
re-derived here, and `own`/`same_track` are what a test hands to `personal_best`, `pb_history` or
`theoretical_best`.

A number a test measured on **one copy** of a drive (a lap count, the size of `raw.csv.gz`, the
laps the driver has deleted since) is pinned with `pinned`:

    PINNED = dict(laps=9, deleted=[])

    ok, why = pinned(IMOLA_SIMHUB, **PINNED)      # False, "the drive has 7 laps, this test was
                                                  # written on 9" on the rig's own copy
    if ok:
        assert len(hidden) == 4

`unless_pinned(...)` is the same check as a skip marker and `require_pinned(...)` is the same check
inside a test body; both print the difference the test found. The rule behind it, from the rig check
of v0.3.9: a test that uses one of the driver's drives takes its expected answer from that drive as
it is now, or skips with a reason that names the difference — it never fails because the driver
deleted a lap or because a drive is longer.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from core import session as sessions
from laps import pb

REPO = Path(__file__).resolve().parent.parent

#: What the app itself reads and writes: `core.session.sessions_dir()`. On the rig, the driver's own
#: drives — `sessions\\<YYYY-MM-DD_HHMM>_<game>_<track>_<car>\\` (CONTRACT.md §2).
SESSIONS = REPO / "sessions"

#: The copies the development PC carries instead. None of them is shipped with the app.
SCRATCH = REPO / ".scratch"
RIG = SCRATCH / "rig"                      # 2026-11-29 11:34 (clean) and 16:03 (crash, restart, pit)
IMOLA = SCRATCH / "rig_imola" / "sessions"  # 2026-11-30 native and SimHub
MONZA = SCRATCH / "rig_monza" / "sessions"  # 2026-11-29 28 laps, native
OLD = SCRATCH / "old" / "sessions"          # the 16:04 SimHub folder, two-row lap files
NEW_1901 = SCRATCH / "new_1901_ams2" / "sessions"     # sent with the 2026-11-30 rig report
NEW_1437 = SCRATCH / "new_1437_automobi" / "sessions"  # ditto, SimHub

#: Every place a copy of a drive is known to sit on the development PC; `drive` searches them in order.
ROOTS = (RIG, IMOLA, MONZA, OLD, NEW_1901, NEW_1437)

#: The rig's fixed copy of all its drives (2026-12-18): what a test about one drive reads, so a lap the
#: driver or the clean-up deletes from `sessions/` later cannot change the test's input. See the module
#: text. `drive`, `all_drives` and `_readable` all search it first, so a test over "every recording here"
#: reads each drive once, from the frozen copy, and a drive recorded after the copy was made from
#: `sessions/`.
FROZEN = SCRATCH / "frozen"


def places(*roots: Path | str) -> tuple[Path, ...]:
    """The frozen copy, then `sessions/`, then each root given, or the known `.scratch` roots."""
    return (FROZEN, SESSIONS) + tuple(Path(root) for root in (roots or ROOTS))


def drive(name: str, *roots: Path | str) -> Path:
    """The folder of the drive called `name`, wherever this machine keeps it.

    `.scratch/frozen/<name>` wins where it exists — the rig's fixed copy, which no delete reaches — then
    `sessions/<name>`, the drive the driver actually drove (an older `.scratch` copy must never be
    preferred to it), then the first of `roots` (default `ROOTS`) that has `<name>`.
    When neither has it the path of the first `.scratch` candidate is returned and the folder simply
    does not exist, which is what the `needs` marker (or an in-test `require`) reads.
    """
    candidates = [root / name for root in places(*roots)]
    for candidate in candidates:
        if candidate.is_dir():
            return candidate
    return candidates[0]                 # nowhere: the path a drive of that name would have


def where(folder: Path | str) -> str:
    """The place a folder was found in, for a failure message: `sessions/<name>` reads on the rig."""
    folder = Path(folder)
    try:
        return str(folder.relative_to(REPO))
    except ValueError:
        return str(folder)


def here(folder: Path | str) -> bool:
    """Is this recording on this machine (a session folder carries `session.json` and `laps/`)?"""
    folder = Path(folder)
    return (folder / "session.json").is_file() and (folder / "laps").is_dir()


def missing(folder: Path | str) -> bool:
    """No such drive here: `sessions/<name>` and every `.scratch` copy are absent."""
    return not here(folder)


def needs(folder: Path | str, what: str) -> pytest.MarkDecorator:
    """Skip a test that needs `folder` when neither `sessions/` nor `.scratch/` has the recording."""
    return pytest.mark.skipif(missing(folder),
                              reason=f"{what} is in neither sessions/ nor .scratch/ on this machine")


# ------------------------------------------------------------------------------------------------
# What a drive is *made of*: the shape a test needs, and the skip when the drive is not in it
# ------------------------------------------------------------------------------------------------
#
# Rig check 2026-12-05 §10: the driver converted 33 of their drives with v0.3.25's own conversion
# (`ingest.convert`), so on the rig a lap is `laps/lap_NNN.colz` — the binary record — and, for a
# drive whose stream was intact, there is no `raw.csv.gz` at all. **72 tests failed** there, nearly
# all of them because they opened `lap_NNN.csv` or `raw.csv.gz` by hand. A test may only use a drive
# in a shape the test can read:
#
#   * a test that needs a **lap's rows** asks `lap(folder, number)` (or `laps.columns.lap_file_of` /
#     `lap_files` / `load`) and gets them from the record or from the text — the same rows either way;
#   * a test that needs the **unlatched stream** (`raw.csv.gz`: the `lap_valid` flip, the lap counter,
#     a restart between two laps) asks `needs_stream` / `require_stream` and **skips**, naming the
#     drive and its shape, when the drive has no stream. A conversion keeps a damaged stream as
#     evidence, so the crash drives still answer this;
#   * a test about the text path itself (a store built from a CSV, the size of the text) asks
#     `needs_text_laps` / `require_text_laps` and skips on a converted drive.
#
# A drive in a shape the test cannot use is a **skip**, never a failure: the driver's pool changes
# under a test, and `ingest.convert` is the app doing what the driver asked, not a fault.

#: The stream's name, spelled as `core.session.RAW_CSV` and every reader spells it.
STREAM_NAME = "raw.csv.gz"


def stream(folder: Path | str) -> Path | None:
    """The drive's unlatched stream, or None when this drive has none (a converted drive has none)."""
    path = Path(folder) / STREAM_NAME
    return path if path.is_file() else None


def has_stream(folder: Path | str) -> bool:
    """Does this drive still carry `raw.csv.gz`?"""
    return stream(folder) is not None


def _laps_of(folder: Path | str) -> list[Path]:
    from laps.columns import lap_files

    return lap_files(folder)


def text_laps(folder: Path | str) -> list[Path]:
    """The laps this drive still keeps as **text** (`laps/lap_NNN.csv`) — none on a converted drive."""
    return [path for path in _laps_of(folder) if path.suffix.lower() == ".csv"]


def shape(folder: Path | str) -> str:
    """What a drive is made of, in one phrase for a skip: "4 lap records and no raw.csv.gz".

    Written for the sentence a skip prints, so it says the two things that matter: how the laps are
    stored (`lap_NNN.colz`, a record, or `lap_NNN.csv`, the text) and whether the stream is there.
    """
    folder = Path(folder)
    laps = _laps_of(folder)
    records = sum(1 for path in laps if path.suffix == ".colz")
    text = len(laps) - records
    if not laps:
        stored = "no lap file at all"
    elif records and not text:
        stored = f"{records} lap record{'s' if records != 1 else ''} (laps/lap_NNN.colz)"
    elif text and not records:
        stored = f"{text} text lap file{'s' if text != 1 else ''} (laps/lap_NNN.csv)"
    else:
        stored = f"{records} lap records and {text} text lap files"
    return f"{stored} and {'a' if has_stream(folder) else 'no'} raw.csv.gz"


def _stream_reason(folder: Path | str, what: str) -> str:
    return (f"{what} ({where(folder)}) has {shape(folder)}: this test reads the drive's unlatched "
            f"stream, which the conversion removed — the lap's `lap_valid` flip, the lap counter and "
            f"a restart between two laps are only in `{STREAM_NAME}` (a lap file latches the verdict)")


def needs_stream(folder: Path | str, what: str) -> pytest.MarkDecorator:
    """A skip marker for a test that reads the stream's rows (`raw.csv.gz`) and needs it to exist."""
    return pytest.mark.skipif(not has_stream(folder), reason=_stream_reason(folder, what))


def require_stream(folder: Path | str, what: str) -> Path:
    """The same check inside a test body (a fixture, a loop): the stream's path, or a skip."""
    if not has_stream(folder):
        pytest.skip(_stream_reason(folder, what))
    return Path(folder) / STREAM_NAME


def _text_reason(folder: Path | str, what: str) -> str:
    return (f"{what} ({where(folder)}) has {shape(folder)}: this test is about the text path itself "
            f"(a column store built from `lap_NNN.csv`), and a converted lap has no text")


def needs_text_laps(folder: Path | str, what: str) -> pytest.MarkDecorator:
    """A skip marker for a test about the text path — a store built from, or the size of, the CSV."""
    return pytest.mark.skipif(not text_laps(folder), reason=_text_reason(folder, what))


def require_text_laps(folder: Path | str, what: str) -> Path:
    """The same check inside a test body: the folder, or a skip naming the drive and its shape."""
    if not text_laps(folder):
        pytest.skip(_text_reason(folder, what))
    return Path(folder)


def lap(folder: Path | str, number: int) -> tuple[list[str], list[dict]]:
    """One lap's `(columns, rows)` the way the app reads it: `laps/columns`, record or text alike.

    `core.csvio.read_csv(lap_NNN.csv)` and `laps.columns.rows_for` answer the same rows — the record
    is the same values in the new container — so a test that needs a lap's rows names the lap and
    lets this resolve it. Naming `laps/lap_{number:03d}.csv` by hand is what broke every converted
    drive on the rig (2026-12-05 §10).
    """
    from laps.columns import lap_file_of, rows_for

    path = lap_file_of(Path(folder) / "laps" / f"lap_{number:03d}.csv")
    return rows_for(path)


def lap_numbers(folder: Path | str) -> list[int]:
    """Every lap number this drive states, oldest first — from `laps.columns.lap_files`."""
    numbers = []
    for path in _laps_of(folder):
        digits = "".join(char for char in path.stem if char.isdigit())
        if digits:
            numbers.append(int(digits))
    return sorted(numbers)



def require(folder: Path | str, what: str) -> Path:
    """The same check inside a test body, when a marker cannot be used (a fixture, a loop)."""
    if missing(folder):
        pytest.skip(f"{what} is in neither sessions/ nor .scratch/ on this machine")
    return Path(folder)


def all_drives(*roots: Path | str) -> list[Path]:
    """Every real drive this machine has, one folder per name: the frozen copy, then `sessions/` first.

    The union of the frozen copy, `sessions/` and the `.scratch` roots: an app folder with more than one
    (the development one, or the rig with its frozen copy) sees each drive once, and a test over "every
    recording here" tests it once.
    """
    seen: dict[str, Path] = {}
    for root in places(*roots):
        if not root.is_dir():
            continue
        for candidate in sorted(root.iterdir()):
            if candidate.is_dir() and (candidate / "session.json").is_file():
                seen.setdefault(candidate.name, candidate)
    return list(seen.values())


def _answer(folder: Path) -> dict:
    """A folder's summary as `laps.pb` reads it, or `{}` when this machine cannot read the folder."""
    try:
        return sessions.summary(folder)
    except Exception:                      # one unreadable folder never costs a test (CONTRACT §13 D1)
        return {}


def _readable(*roots: Path | str) -> list[Path]:
    """Every folder the app's reader would open in `places(*roots)`: one per drive name, in that order
    (the frozen copy, then `sessions/`).

    The corpus a page or a test asks about is a list of folders `core.session.list_session_folders`
    gives — a folder the reader cannot open is not one of them — so the narrowing below searches that
    list and not a bare directory listing.
    """
    seen: dict[str, Path] = {}
    for root in places(*roots):
        root = Path(root)
        if not root.is_dir():
            continue
        for folder in sessions.list_session_folders(root):
            seen.setdefault(folder.name, folder)
    return list(seen.values())


def own(folder: Path | str, *roots: Path | str) -> list[Path]:
    """The folders of **one drive**: the drive itself, then the copies of it — never its parent.

    G41, rig 2026-12-02: `sessions/` on the rig holds all 40 drives, both windows of each, so a test
    that handed the foundation `<drive>.parent` gave it forty folders and got answers about a corpus
    it never asked for (History's trend: twelve track rows where the test expected one). A test about
    one drive asks here for that drive's folders.

    "One drive" is not decided here: it is the dimension `laps.pb` already keeps — one drive recorded
    by two windows is **one** drive, so `_same_drive` (same car, track and layout, `date_utc` within
    `SAME_DRIVE_S`) says which folders are copies of the same afternoon. The drive the caller named
    comes first, the copies follow in folder-name order, and a drive this machine does not have
    answers with the path it would have — so the `needs` marker still reads it.
    """
    folder = Path(folder)
    if missing(folder):
        return [folder]
    mine = _answer(folder)
    copies = [other for other in _readable(*roots)
              if other != folder and pb._same_drive(mine, _answer(other))]
    return [folder] + sorted(copies)


def same_track(folder: Path | str, *roots: Path | str) -> list[Path]:
    """Every real folder on this drive's car, track and layout — the pool an ideal lap may add up.

    A lap time is one drive's; the **ideal** lap (`analysis.theory`) is the best micro-sector of every
    lap that may compete, so narrowing it to one folder would leave every sector measured once and the
    sum untrusted (measured: the 19:01 Nordschleife drive alone gives `thin` = all 127 sectors,
    `trusted=False`). So the answer here is the dimension the ideal lap itself uses — `laps.pb.identity`
    (car, track, layout) — and never "every folder this machine holds". One copy per drive is *not*
    applied: `laps.pb.one_copy` decides that inside `theoretical_best`, and a second decision here
    could disagree with it.

    G41, rig 2026-12-02: this is what the Nordschleife ideal test asks, so the rig's Sebring, Monza
    and Imola drives no longer enter a Nordschleife sum.
    """
    folder = Path(folder)
    if missing(folder):
        return [folder]
    keys = pb.identity(_answer(folder))
    if not all(keys):
        return [folder]
    others = [other for other in _readable(*roots)
              if other != folder and pb.identity(_answer(other)) == keys]
    return [folder] + sorted(others)


#: How a fact about a drive is named in a skip sentence: "the drive has 7 laps, this test was written
#: on 9". The label, then a way to show the value.
_FACTS = {
    "laps": ("laps", lambda value: "no recorded laps" if value is None else str(value)),
    "raw_bytes": ("raw.csv.gz bytes", lambda value: f"{value:,}" if value is not None else "none"),
    "deleted": ("deleted laps", lambda value: "none" if not value else str(list(value))),
    "lap_files": ("lap files", lambda value: str(value) if value is not None else "none"),
}


def facts(folder: Path | str) -> dict[str, object]:
    """What the drive folder itself states: recorded laps, deleted laps, stream size, lap files.

    Read from the folder as the app reads it (`utf-8-sig`, A17): a `session.json` the driver saved
    from Notepad must not turn a pin into a crash. A folder that states nothing gives `None`.
    """
    folder = Path(folder)
    try:
        meta = json.loads((folder / "session.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        meta = {}
    laps = meta.get("laps") if isinstance(meta, dict) else None
    deleted = meta.get("deleted_laps") if isinstance(meta, dict) else None
    stream = folder / "raw.csv.gz"
    lap_files = folder / "laps"
    return {
        "laps": len(laps) if isinstance(laps, list) else None,
        "deleted": sorted(int(number) for number in deleted or []) if isinstance(deleted, list)
                   else ([] if deleted is None else None),
        "raw_bytes": stream.stat().st_size if stream.is_file() else None,
        "lap_files": (sum(1 for path in lap_files.glob("*.csv")) if lap_files.is_dir() else None),
    }


def pinned(folder: Path | str, *, laps: int | None = None, raw_bytes: int | None = None,
           deleted: list[int] | None = None, lap_files: int | None = None) -> tuple[bool, str]:
    """Is this the copy of the drive a test's numbers were measured on? `(True, "")` — or `(False, why)`.

    The rig check of v0.3.9 is the reason this exists: the driver deletes laps, and a drive keeps
    growing while it is recorded. A test that pinned `9 laps` / `44,018,056 bytes` on the development
    copy must **not** fail when it meets the driver's — it takes its expected answer from the drive it
    has, or skips with the difference it found. `pinned` says which difference:

        >>> pinned(folder, laps=9)          # the driver deleted laps 1 and 2
        (False, 'the drive has 7 laps, this test was written on 9')

    Every fact given is checked in the order `laps`, `raw_bytes`, `deleted`, `lap_files`; the first
    difference is the one reported. A fact left `None` is not checked.
    """
    wanted = {"laps": laps, "raw_bytes": raw_bytes, "deleted": deleted, "lap_files": lap_files}
    if missing(folder):
        return False, "the drive is in neither sessions/ nor .scratch/ on this machine"
    have = facts(folder)
    for key, expected in wanted.items():
        if expected is None:
            continue
        label, show = _FACTS[key]
        if have[key] != expected:
            return False, (f"the drive has {show(have[key])} {label}, "
                           f"this test was written on {show(expected)}")
    return True, ""


def unless_pinned(folder: Path | str, what: str, **expected) -> pytest.MarkDecorator:
    """A skip marker for a test whose numbers were measured on one copy of `what` (see `pinned`)."""
    ok, why = pinned(folder, **expected)
    return pytest.mark.skipif(not ok, reason=f"{what}: {why}")


def require_pinned(folder: Path | str, what: str, **expected) -> Path:
    """The same check inside a test body, when a marker cannot be used (a fixture, a loop)."""
    ok, why = pinned(folder, **expected)
    if not ok:
        pytest.skip(f"{what}: {why}")
    return Path(folder)
