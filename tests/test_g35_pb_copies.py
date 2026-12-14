"""G35 (a) and (b) — one physical lap is one PB, and the conditions sentence agrees with itself.

Two faults the rig found (FIX-LIST G35, 2026-12-03), both in the *answer* `laps.pb` hands a page and
in the sentence the Report's header puts beside it.

**(a) One physical lap is one PB.** The native window and the SimHub window of one drive record the
same lap twice, milliseconds apart, and `NATIVE_SOURCES`/`_same_drive` already said the two folders
are one drive. But `personal_best` still let both compete, so whichever window happened to time the
lap a hair quicker became the all-time best — and the native drive's own ★ lap then read **+0.613 s
"vs all-time best" against a lap of its own drive** (Sebring lap 8: native 2:11.493, SimHub 2:10.880;
Monza 105.957419 against 105.956971, the one failing test of that rig run). The rule was always "the
windows of one drive count once, native copy kept": `one_copy` now makes the *answer* obey it, in
both `personal_best` and `personal_bests` (the History card), and `native_folder` names the copy. A
drive recorded through SimHub alone keeps its own PB — nothing else recorded it.

**(b) The conditions sentence says one thing.** On a SimHub drive (`unknown` weather) the header said
"lap 8 · dry (**different conditions**)" while the same page's rows said "(conditions unknown)", and
it said "different conditions" on a native drive with no usable lap left, whose weather nobody can
assert. Both came from reading `same_conditions` — which is False whenever the PB is not *in* this
drive's keys, including when this drive states none. `laps.pb.conditions_sentence` is now the one
rule (nothing / "conditions unknown" / "different conditions"), used by `PersonalBest.conditions_note`
for the header, by `analysis.pbcompare.conditions_sentence` for the Report's per-lap cell, and the
PB's own weather is printed only while that sentence is empty.

Everything runs on synthetic folder pairs built to the rig's shape (one `native_ams2`, one `simhub`,
dates inside `SAME_DRIVE_S`, the SimHub clock a few milliseconds quicker) and on the real drives in
`sessions/` or `.scratch/` (`tests/real_drives.py`), skipped with a reason where a drive is absent.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from real_drives import drive, needs

from analysis import pbcompare
from core import serve, session as sessions
from ingest.synthetic import SyntheticTrack, write_session
from laps import history, pb

RING = SyntheticTrack("Test Ring", "GP", 4_300.0, 2, corners=8, corner_radius_m=20.0)

DRY = {"label": "dry", "temp_band": "cold"}
WET = {"label": "wet", "temp_band": "cold"}
UNKNOWN = {"label": "unknown"}

#: The rig's own clocks. Sebring lap 8 is the case the driver reported: 2:10.880 through SimHub while
#: the native copy of the same lap is 2:11.493 (+0.613 on the native Report's own ★ lap). Monza's
#: quickest lap is the one failing rig test: 105.957419 native, 105.956971 through SimHub.
SEBRING_NATIVE = (133.900, 132.400, 131.493)
SEBRING_SIMHUB = (133.900, 132.400, 130.880)
MONZA_NATIVE = (106.400, 106.100, 105.957419)
MONZA_SIMHUB = (106.400, 106.100, 105.956971)

MONZA = drive("2026-11-29_2140_ams2_monza_formula-hitech-gen1-model3-low-d")
NURB_1603 = drive("2026-11-29_1603_ams2_nurburgring-2020_formula-hitech-gen1-model3-2")
NURB_1604 = drive("2026-11-29_1604_ams2_nurburgring-2020_formula-hitech-gen1-model3")


# ------------------------------------------------------------------------------------------ fixtures
def _retime(folder: Path, times: tuple[float, ...] | list[float] | None = None, *,
            conditions: dict | None = None, date_utc: str | None = None,
            source: str | None = None) -> Path:
    """Give a synthetic folder the lap times, conditions, date and source this test wants."""
    meta = json.loads((folder / "session.json").read_text(encoding="utf-8"))
    if times is not None:
        assert len(times) == len(meta["laps"]), (len(times), len(meta["laps"]))
        for lap, time_s in zip(meta["laps"], times):
            lap.update({"type": "timed", "valid": True, "time_s": time_s})
    if conditions is not None:
        for lap in meta["laps"]:
            lap["conditions"] = dict(conditions)
    if date_utc:
        meta["date_utc"] = date_utc
    if source:
        meta["source"] = source
    (folder / "session.json").write_text(json.dumps(meta), encoding="utf-8")
    return folder


def _natural(folder: Path) -> float:
    """The quickest lap time the recorder itself claimed for a freshly written synthetic folder."""
    meta = json.loads((folder / "session.json").read_text(encoding="utf-8"))
    return min(float(lap["time_s"]) for lap in meta["laps"])


def _scale(folder: Path, factor: float) -> Path:
    """Make a synthetic folder `factor` times slower — in its rows, its raw stream and its claims.

    The Report measures a gap on the **rows'** clock, not on `session.json`'s claim, so a test that
    wants the rig's real "+0.613" has to move the rows. Same helper as
    `tests/test_g33_placement.py::_pace`, which needs it for its 12 % gap.
    """
    import csv
    import gzip
    meta = json.loads((folder / "session.json").read_text(encoding="utf-8"))
    raw_rows: list[dict] = []
    for path in sorted((folder / "laps").glob("lap_*.csv")):
        number = int(path.stem.split("_")[1])
        with path.open(encoding="utf-8") as handle:
            rows = list(csv.DictReader(handle))
        for row in rows:
            row["t_s"] = f"{float(row['t_s']) * factor:.6f}"
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
        for row in rows:
            raw_rows.append({**row, "lap": str(number)})
        for lap in meta["laps"]:
            if int(lap.get("number") or 0) == number:
                lap["time_s"] = round(float(rows[-1]["t_s"]), 3)
    with gzip.open(folder / "raw.csv.gz", "wt", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(raw_rows[0]))
        writer.writeheader()
        writer.writerows(raw_rows)
    (folder / "session.json").write_text(json.dumps(meta), encoding="utf-8")
    return folder


def _later(date_utc: str, seconds: float) -> str:
    """`date_utc` moved `seconds` on, in the folder's own spelling — never a hard-coded clock."""
    moment = datetime.fromisoformat(str(date_utc).replace("Z", "+00:00"))
    return (moment + timedelta(seconds=seconds)).isoformat().replace("+00:00", "Z")


def _clear() -> None:
    """Every cache that could hold a stale answer for these folders."""
    from analysis import timeloss
    from laps.read import clear_cache
    clear_cache()
    timeloss.clear_caches()
    pb.forget()


def _window(base: Path, times: tuple[float, ...] | list[float], *, source: str, date_utc: str,
            conditions: dict | None = DRY, track: SyntheticTrack = RING) -> Path:
    """One session folder of a drive at `times`, recorded by `source` at `date_utc`."""
    folder = write_session(base, track, laps=len(times), hz=20.0)
    return _retime(folder, times, conditions=conditions, date_utc=date_utc, source=source)


def _pair(base: Path, *, native_times, twin_times, conditions: dict = DRY,
          twin_conditions: dict | None = None, date_utc: str = "2026-11-29T21:40:00Z",
          gap_s: float = 2.0, track: SyntheticTrack = RING) -> tuple[Path, Path]:
    """The rig's shape: one `native_ams2` folder and one `simhub` folder of the same drive.

    The two dates sit inside `laps.pb.SAME_DRIVE_S` (a couple of seconds apart, as the two windows of
    the rig write them) and the SimHub copy's clock is a hair quicker — the situation that made the
    twin the PB.
    """
    native = _window(base, native_times, source="native_ams2", date_utc=date_utc, conditions=conditions,
                     track=track)
    twin = _window(base, twin_times, source="simhub", date_utc=_later(date_utc, gap_s),
                   conditions=conditions if twin_conditions is None else twin_conditions, track=track)
    _clear()
    return native, twin


def _best(folder: Path) -> float | None:
    """The quickest lap of `folder` that may be a PB, from the one authority (`core.session.summary`)."""
    times = [float(row["time_s"]) for row in pb.qualifying(sessions.summary(folder))]
    return min(times) if times else None


@pytest.fixture()
def client(tmp_path, monkeypatch):
    """A page client over an empty `sessions/` the test fills, with every cache dropped."""
    base = tmp_path / "sessions"
    base.mkdir()
    monkeypatch.setattr(serve, "SESSIONS_DIR", base)
    monkeypatch.setattr(serve, "_service", None)
    serve._REPORT_CACHE.clear()
    _clear()
    from fastapi.testclient import TestClient
    yield base, TestClient(serve.app)
    serve._REPORT_CACHE.clear()


def _pbline(page: str) -> str:
    """The one line under the Report's title: `<p class='pbline'>…</p>`."""
    assert "<p class='pbline'>" in page, "the Report has no all-time-best line"
    return page.split("<p class='pbline'>", 1)[1].split("</p>", 1)[0]


# ------------------------------------------------------ (a) one physical lap is one PB
def test_the_pb_of_a_drive_with_a_twin_is_the_native_copy(tmp_path) -> None:
    """The rig's Sebring case: the SimHub window's quicker clock is not the answer.

    Before this rule the answer was 130.880 s from the SimHub folder, so the native Report printed its
    own ★ lap 8 at **+0.613 s vs all-time best** — a lap behind the record on its own drive.
    """
    base = tmp_path / "sessions"
    base.mkdir()
    native, twin = _pair(base, native_times=SEBRING_NATIVE, twin_times=SEBRING_SIMHUB)
    folders = sessions.list_session_folders(base)
    assert len(folders) == 2
    best = pb.personal_best(native, folders=folders)
    assert best is not None
    assert (best.folder, best.session_id, best.source) == (native, native.name, "native_ams2")
    assert (best.lap, best.time_s) == (3, 131.493), \
        "the SimHub twin's clock became the PB of a drive whose native copy is on disk"
    assert best.native_folder == native, "the native copy was not carried for the Lines tab"
    # the native drive's own ★ lap *is* the PB, so no lap of it is behind the record on its own drive
    assert pb.gap_to(best, 131.493) == 0.0
    assert _best(twin) == 130.880, "the fixture no longer has the twin a hair quicker"


def test_one_drive_is_one_candidate_even_when_the_twin_is_the_folder_asked_about(tmp_path) -> None:
    """Both copies never appear as two candidates: the card is one row, and the twin answers the same.

    A driver who opens the SimHub folder still reads the *drive's* PB — the answer cannot depend on
    which window's folder the page was opened from, or the same afternoon would have two records.
    """
    base = tmp_path / "sessions"
    base.mkdir()
    native, twin = _pair(base, native_times=MONZA_NATIVE, twin_times=MONZA_SIMHUB)
    folders = sessions.list_session_folders(base)
    best = pb.personal_best(native, folders=folders)
    assert best is not None and (best.folder, best.time_s) == (native, 105.957419)
    asked_from_twin = pb.personal_best(twin, folders=folders)
    assert asked_from_twin is not None
    assert (asked_from_twin.folder, asked_from_twin.lap, asked_from_twin.time_s) == \
        (native, 3, 105.957419), "the twin's folder answered with its own clock"
    cards = pb.personal_bests(folders)
    assert [(card.session_id, card.time_s) for card in cards] == [(native.name, 105.957419)], \
        "one drive became two PB candidates"


def test_the_rigs_monza_card_with_both_copies_is_the_drive_own_lap(tmp_path) -> None:
    """`test_the_real_monza_card_is_the_lap_the_drive_holds`, on a folder pair built to the rig's shape.

    On the rig that test found the card holding the SimHub folder's 105.956971 while the native copy of
    the same lap is 105.957419 (the one failing test of the release). The pair here is one `native_ams2`
    folder and one `simhub` folder two seconds apart, the SimHub clock 0.0004 s quicker — the rig's
    two windows — and the card must be the native lap: its time, its session, its own lap number and a
    link that opens it.
    """
    base = tmp_path / "sessions"
    base.mkdir()
    native, twin = _pair(base, native_times=MONZA_NATIVE, twin_times=MONZA_SIMHUB,
                         date_utc="2026-11-29T21:40:00Z")
    folders = sessions.list_session_folders(base)
    card = history.pb_card(native, folders=folders)
    assert card is not None
    best = _best(native)
    assert card["time_s"] == best == 105.957419
    assert card["session_id"] == native.name
    assert card["lap"] in [row["number"] for row in pb.qualifying(sessions.summary(native))
                           if float(row["time_s"]) == best]
    assert card["href"] == f"/session/{native.name}?lap={card['lap']}&tab=report"
    assert card["native_folder"] == str(native)
    assert _best(twin) == 105.956971 and _best(twin) < best, \
        "the fixture no longer has the SimHub copy a few milliseconds quicker"


def test_a_simhub_only_drive_still_gives_its_own_pb(tmp_path) -> None:
    """Nothing else recorded it: a drive with no native copy answers with its own clock.

    The native drive here is a *different* one — hours earlier, outside `SAME_DRIVE_S` — so the two
    are two drives and the quickest lap still wins.
    """
    base = tmp_path / "sessions"
    base.mkdir()
    _window(base, (140.0, 141.0), source="native_ams2", date_utc="2026-11-29T08:00:00Z")
    alone = _window(base, (130.0, 131.0), source="simhub", date_utc="2026-11-29T14:37:00Z",
                    conditions=UNKNOWN)
    _clear()
    folders = sessions.list_session_folders(base)
    best = pb.personal_best(alone, folders=folders)
    assert best is not None
    assert (best.folder, best.time_s, best.source) == (alone, 130.0, "simhub")
    assert best.native_folder is None, "a SimHub-only drive claimed a native copy it has not"
    only_itself = pb.personal_best(alone, folders=[alone])
    assert only_itself is not None and only_itself.time_s == 130.0


def test_a_native_copy_with_no_usable_lap_leaves_its_drive_with_no_pb(tmp_path) -> None:
    """The native folder is the record: a lap deleted there is not resurrected by its SimHub twin.

    This is the boundary of "the native copy is the record" and it is the safe side of it. When the
    native folder is on disk but none of its laps may be a PB — the driver deleted the lap, or AMS2
    marked it invalid — the drive answers **nothing**. Falling back to the SimHub twin would bring
    back, as the all-time best, exactly the lap the driver removed from the native drive, and a
    SimHub window cannot even say whether a lap was valid (FIX-LIST C3). Removing the *folder*, on
    the other hand, leaves the SimHub recording as the only copy of that afternoon, and it answers
    with its own lap again — what is on disk decides, and a drive recorded through SimHub alone has
    always had its own PB.
    """
    import shutil

    base = tmp_path / "sessions"
    base.mkdir()
    native, twin = _pair(base, native_times=(140.0, 141.0), twin_times=(130.0, 131.0))
    meta = json.loads((native / "session.json").read_text(encoding="utf-8"))
    for lap in meta["laps"]:                      # the lap was deleted on the native drive
        lap.update({"valid": False, "type": "timed"})
    (native / "session.json").write_text(json.dumps(meta), encoding="utf-8")
    _clear()
    folders = sessions.list_session_folders(base)
    assert pb.qualifying(sessions.summary(native)) == []
    # G45 (rig 2026-12-03 H1): the SimHub copy's *answers* are the record's now — its 130 s lap reads
    # invalid here because the native recording says so — so what this fixture has to show is that the
    # lap is still in the twin's own recording, which is the lap that must not be resurrected
    from laps.authority import lap_answers
    assert min(answer.time_s for answer in lap_answers(twin).values() if answer.usable) == 130.0, \
        "the fixture no longer has a SimHub lap to resurrect"
    assert _best(twin) is None, "the copy still answers from its own window"
    assert pb.personal_best(native, folders=folders) is None
    assert pb.personal_best(twin, folders=folders) is None, \
        "the SimHub twin resurrected a lap the native drive no longer holds"
    assert pb.personal_bests(folders) == [], "the card named a lap the drive does not hold"
    # …and with the native folder gone, the SimHub recording is the only copy of that afternoon
    shutil.rmtree(native)
    _clear()
    left = sessions.list_session_folders(base)
    assert [folder.name for folder in left] == [twin.name]
    best = pb.personal_best(twin, folders=left)
    assert best is not None and (best.folder, best.time_s, best.native_folder) == (twin, 130.0, None)


def test_a_drive_row_in_history_is_the_same_lap_as_its_pb(tmp_path) -> None:
    """One question, one answer: the drive's History row and the all-time best cannot disagree.

    The row used to be "whichever window timed it quicker" while the PB had become the native copy's
    lap (G35 (a)), so on Sebring History showed the drive **beating by 0.613 s the record that is its
    own lap**. The row is now `laps.pb.one_copy`'s copy too: the native one, and its gap to the PB it
    faces is 0.000 and not negative.
    """
    base = tmp_path / "sessions"
    base.mkdir()
    native, twin = _pair(base, native_times=SEBRING_NATIVE, twin_times=SEBRING_SIMHUB)
    folders = sessions.list_session_folders(base)
    assert _best(twin) == 130.880 and _best(native) == 131.493, "the fixture is not the rig's shape"
    rows = history.pb_history(folders)
    assert len(rows) == 1, f"one drive became {len(rows)} rows"
    row = rows[0]
    assert (row["session_id"], row["best_s"]) == (native.name, 131.493), \
        "History named the SimHub window's clock for a lap whose native copy is on disk"
    assert row["gap_s"] is None and row["was_pb"] is False      # nothing earlier to beat
    assert row["href"] == f"/session/{native.name}?lap={row['lap']}&tab=report"
    # …and the row and the all-time best are the same lap, so neither can be under the other
    best = pb.personal_best(native, folders=folders)
    assert best is not None and (best.session_id, best.time_s) == (row["session_id"], row["best_s"])
    # the SimHub folder still lists the row: History lists folders, not only laps
    assert row["sessions"] == sorted([native.name, twin.name])


def test_a_second_drive_is_measured_against_the_native_lap_of_the_first(tmp_path) -> None:
    """Two drives: the later one's gap is measured against the PB the first one actually holds.

    The first drive's SimHub twin is quicker than its native recording, so a trend built on "the
    quicker window" measured every later drive against a clock its own ★ lap could not match.
    """
    base = tmp_path / "sessions"
    base.mkdir()
    first_native, _first_twin = _pair(base, native_times=(120.0, 121.0), twin_times=(119.0, 120.0),
                                      date_utc="2026-11-29T09:00:00Z")
    _window(base, (122.0, 123.0), source="native_ams2", date_utc="2026-11-29T15:00:00Z")
    _clear()
    rows = history.pb_history(sessions.list_session_folders(base))
    assert [row["best_s"] for row in rows] == [120.0, 122.0]
    assert rows[1]["pb_then_s"] == 120.0 and rows[1]["gap_s"] == 2.0


@needs(MONZA, "the 2026-11-29 21:40 Monza drive")
def test_the_real_monza_drive_is_its_own_pb() -> None:
    """The real drive, on whichever copies this machine has: its own ★ lap is the PB of its drive."""
    folders = sessions.list_session_folders(MONZA.parent)
    pb.forget()
    best = pb.personal_best(MONZA, folders=folders)
    if best is None or _best(MONZA) is None:
        pytest.skip("this copy of the Monza drive has no qualifying lap")
    assert best.time_s == _best(MONZA), "the drive's own quickest whole lap is not its PB"
    assert best.folder == MONZA, best.folder
    # and the card is that lap: the rig's own pin, on whatever copies this machine keeps
    card = history.pb_card(MONZA, folders=folders)
    assert card is not None and card["time_s"] == best.time_s and card["session_id"] == MONZA.name


@needs(NURB_1603, "the 2026-11-29 16:03 Nordschleife drive")
@needs(NURB_1604, "the 2026-11-29 16:04 SimHub copy of that drive")
def test_the_real_nordschleife_pair_answers_the_native_copy() -> None:
    """A real pair where the SimHub window *is* quicker: 16:04 timed lap 10 some 60 ms under 16:03.

    `personal_best` answered 16:04's clock before this rule; the drive's own recording is 16:03, and
    that is the lap the answer must name.
    """
    folders = [folder for folder in (NURB_1603, NURB_1604) if folder.is_dir()]
    assert len(folders) == 2, "this machine has only one copy of the 16:03 drive"
    pb.forget()
    native_best, twin_best = _best(NURB_1603), _best(NURB_1604)
    if native_best is None or twin_best is None or twin_best >= native_best:
        pytest.skip(f"the SimHub copy is not the quicker one here ({twin_best} vs {native_best})")
    best = pb.personal_best(NURB_1603, folders=folders)
    assert best is not None
    assert best.folder == NURB_1603 and best.time_s == native_best, \
        "the SimHub copy's quicker clock became the PB of the drive it copies"
    card = history.pb_card(NURB_1603, folders=folders)
    assert card is not None and (card["session_id"], card["time_s"]) == (NURB_1603.name, native_best)


def test_the_native_report_no_longer_shows_its_own_lap_behind_the_record(client) -> None:
    """The rig's actual sentence: the native Report's own ★ lap read "+0.613 vs all-time best".

    Sebring lap 8, reproduced on the rows themselves (the Report's gap is on the rows' clock): the
    native recording of the lap is 131.493 s and the SimHub window timed the same lap 130.880 s. With
    both copies competing, the native drive's quickest lap was measured against a lap **of its own
    drive** and the page printed "+0.613". It must print +0.000 and wear the PB mark: a lap cannot be
    behind the record on the drive that holds the record.
    """
    base, http = client
    native = write_session(base, RING, laps=3, hz=20.0)
    twin = write_session(base, RING, laps=3, hz=20.0)
    natural = _natural(native)
    _retime(native, None, conditions=DRY, date_utc="2026-11-29T21:40:00Z", source="native_ams2")
    _retime(twin, None, conditions=DRY, date_utc="2026-11-29T21:40:02Z", source="simhub")
    _scale(native, 131.493 / natural)
    _scale(twin, 130.880 / natural)
    _clear()
    page = http.get(f"/session/{native.name}?tab=report").text
    quickest = pb.qualifying(sessions.summary(native))
    lap = min(quickest, key=lambda row: float(row["time_s"]))["number"]
    row = page.split(f"<a href='?lap={lap}'>{lap}</a>", 1)[1].split("</tr>", 1)[0]
    cells = [cell for cell in row.split("<td>")[1:]]
    assert cells[3].startswith("+0.000"), cells[3]
    assert "pbmark" in cells[3], "the drive's own ★ lap is not marked as the all-time best"
    # the number the page printed while both copies competed: the twin's lap of this same drive
    from analysis.report import build_report
    report = build_report(native)
    twin_only = pb.personal_best(twin, folders=[twin])
    assert twin_only is not None
    defect = pbcompare.pb_gaps(report, twin_only)[int(lap)]["pb_gap_s"]
    assert defect is not None and abs(defect - 0.613) <= 0.01, \
        f"the fixture no longer reproduces the rig's +0.613 ({defect})"
    assert f"{defect:+.3f}" not in page, f"the native drive is still behind its own lap ({defect:+.3f})"


# ------------------------------------------------- (b) the conditions sentence agrees with itself
def test_the_conditions_rule_is_one_function_for_the_header_and_the_cell() -> None:
    """`laps.pb.conditions_sentence` decides; the Report's cell and the header both ask it."""
    assert pb.conditions_sentence("dry/cold", ("dry/cold",)) == ""
    assert pb.conditions_sentence("dry/cold", ("wet/cold",)) == "different conditions"
    assert pb.conditions_sentence("dry/cold", ()) == "conditions unknown"
    assert pb.conditions_sentence("dry/cold", ("unknown",)) == "conditions unknown"
    assert pb.conditions_sentence("unknown", ("dry/cold",)) == "conditions unknown"
    # a PB built by `personal_best` and a lap's own conditions dict go through the same decision
    best = pb.PersonalBest(session_id="a", folder=Path("/nowhere"), lap=1, time_s=99.5,
                           date_utc="2026-11-29T21:40:00Z", conditions=dict(DRY),
                           source="native_ams2", same_conditions=False, compared_keys=("wet/cold",))
    assert best.conditions_note == "different conditions"
    cell = pbcompare.conditions_sentence(best, WET)
    assert cell and cell.startswith("different conditions: the PB was driven in dry/cold")
    assert pbcompare.conditions_sentence(best, UNKNOWN) == "conditions unknown", \
        "the cell and the header disagree about an unknown weather"
    unknown_pb = pb.PersonalBest(session_id="a", folder=Path("/nowhere"), lap=1, time_s=99.5,
                                 date_utc="2026-11-29T21:40:00Z", conditions=dict(UNKNOWN),
                                 source="simhub", same_conditions=False, compared_keys=("dry/cold",))
    assert unknown_pb.conditions_note == "conditions unknown"
    assert pbcompare.conditions_sentence(unknown_pb, DRY) == "conditions unknown"


def test_the_header_says_conditions_unknown_on_a_simhub_drive(client) -> None:
    """The rig's first case: a SimHub drive must not read "dry (**different conditions**)".

    Its own rows say "(conditions unknown)", and so must the line under the title — and the PB's label
    may not be printed beside a sentence that contradicts it.
    """
    base, http = client
    _window(base, (99.5, 100.0), source="native_ams2", date_utc="2026-11-29T11:34:00Z")
    simhub = _window(base, (103.0, 104.0), source="simhub", date_utc="2026-11-29T14:37:00Z",
                     conditions=UNKNOWN)
    _clear()
    page = http.get(f"/session/{simhub.name}?tab=report").text
    line = _pbline(page)
    assert "conditions unknown" in line, line
    assert "different conditions" not in line, "a drive with no weather claimed a difference"
    assert "· dry" not in line, "the PB's weather was printed beside a sentence about unknown weather"
    assert "different conditions" not in page, \
        "the rows and the header disagree about this drive's weather"
    assert "(conditions unknown)" in page, "the rows no longer say what the header says"


def test_the_header_states_the_weather_the_drive_recorded_even_with_no_usable_lap(client) -> None:
    """G40 (d), the rig's 15:47 case: the drive's rows state `dry/cold`, so the header says it.

    v0.3.17 read the drive's weather off its *usable* laps, so a drive whose only laps had been
    deleted read "(conditions unknown)" although every row it still holds says `dry/cold` — the same
    weather as the PB. `unknown` is for a drive that states no weather (a SimHub recording), not for
    a drive that states one but has no lap left to compare.
    """
    base, http = client
    _window(base, (99.5, 100.0), source="native_ams2", date_utc="2026-11-29T11:34:00Z")
    spent = _window(base, (110.0, 111.0), source="native_ams2", date_utc="2026-11-29T15:47:00Z")
    meta = json.loads((spent / "session.json").read_text(encoding="utf-8"))
    for lap in meta["laps"]:                      # the driver deleted them: the drive is not a lap
        lap.update({"valid": False, "type": "timed"})
    (spent / "session.json").write_text(json.dumps(meta), encoding="utf-8")
    _clear()
    assert pb.qualifying(sessions.summary(spent)) == []
    page = http.get(f"/session/{spent.name}?tab=report").text
    line = _pbline(page)
    assert "conditions unknown" not in line, line
    assert "different conditions" not in line, \
        "a drive with no usable lap left claimed its weather differed from the PB's"
    assert "· dry" in line, "the header did not print the weather the drive's own rows record"


def test_a_drive_with_no_rows_at_all_still_says_conditions_unknown(client) -> None:
    """The boundary: nothing recorded is nothing to assert — `unknown`, never a guess."""
    base, http = client
    _window(base, (99.5, 100.0), source="native_ams2", date_utc="2026-11-29T11:34:00Z")
    empty = _window(base, (110.0, 111.0), source="native_ams2", date_utc="2026-11-29T15:47:00Z")
    meta = json.loads((empty / "session.json").read_text(encoding="utf-8"))
    meta["laps"] = []                             # the folder holds no lap row at all
    (empty / "session.json").write_text(json.dumps(meta), encoding="utf-8")
    (empty / "laps").mkdir(exist_ok=True)
    for path in (empty / "laps").glob("lap_*.csv"):
        path.unlink()
    _clear()
    page = http.get(f"/session/{empty.name}?tab=report").text
    assert "conditions unknown" in _pbline(page), "a drive with no rows claimed a weather"


def test_two_known_weathers_are_the_only_way_to_say_different_conditions(client) -> None:
    """`conditions="any"` across two stated weathers: the sentence says it, and no label sits beside."""
    base, http = client
    dry = _window(base, (99.5, 100.0), source="native_ams2", date_utc="2026-11-29T11:34:00Z")
    wet = _window(base, (105.0, 106.0), source="native_ams2", date_utc="2026-11-29T15:47:00Z",
                  conditions=WET)
    _clear()
    page = http.get(f"/session/{wet.name}?tab=report&pbc=any").text
    line = _pbline(page)
    assert "different conditions" in line, line
    assert "· dry" not in line, "the PB's label was printed beside a sentence that denies it"
    best = pb.personal_best(wet, conditions="any", folders=sessions.list_session_folders(base))
    assert best is not None and best.folder == dry and best.conditions_note == "different conditions"
    # and the rule the header used is the rule the Report's per-lap cell uses
    cell = pbcompare.conditions_sentence(best, WET)
    assert cell == "different conditions: the PB was driven in dry/cold, this lap in wet/cold"


def test_the_header_keeps_the_weather_while_both_sides_state_the_same_one(client) -> None:
    """Two known, equal weathers: no sentence, and the PB's own label stays — the page does not move."""
    base, http = client
    first = _window(base, (101.0, 102.0), source="native_ams2", date_utc="2026-11-29T11:34:00Z")
    second = _window(base, (99.5, 100.0), source="native_ams2", date_utc="2026-11-29T15:47:00Z")
    _clear()
    line = _pbline(http.get(f"/session/{first.name}?tab=report").text)
    assert "conditions unknown" not in line and "different conditions" not in line, line
    assert "lap 1 · dry" in line, line
    best = pb.personal_best(first, folders=sessions.list_session_folders(base))
    assert best is not None and best.conditions_note == ""
    assert second.is_dir()
