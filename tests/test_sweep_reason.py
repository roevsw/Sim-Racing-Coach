"""Why the start-up sweep works old drives out again when new ones arrive — and only those.

**The finding.** Two drives arrived and the sweep also worked out six old ones (`2026-11-29_1512`,
`12-03_1744-2`, `12-06_1913`, `12-07_0154`, both `12-09_1051`). None of those six was written to. The
question is what makes a drive that did not move owe an answer, and why the rest of the pool does not.

**The answer, from the code.** The sweep's `pending` set is `core.warm._needs_redo` per folder, which
asks `laps.facts.drive_state(folder)["fresh"]` — the drive's page record. A record is this drive's
answer while:

1. the rules that made it are this build's (`DRIVE_VERSION`, `DRIVE_RULES`);
2. the drive's own files are the ones it was built from (`drive_key`: `session.json`, `raw.csv.gz`
   and every lap by size and mtime);
3. the native recording it **named** is still beside it (`"twin"`), or — for a record that named
   **no** twin — the number of native recordings of its car and track beside it is the number it was
   built beside (`laps.facts.drive_twins`, `"natives"`).

Only the third can select a handful of old drives when new drives arrive, and it does: a SimHub
window's record holds the native recording's verdict for its laps (`laps.pb.record_answers`), so when
native windows of that car and track appear the window's answer may have changed — and whether one of
them really is its twin costs the pairing itself (`laps.pb`), which is what the redo then does. So the
six were the SimHub windows of the two new drives' car and track that named no twin; a window whose
record names its twin follows only that folder, a native recording's own record has a count of 0 and
never moves for the pool, and a drive of another car and track is untouched.

**And the second half of the same fact**: while a native recording of that car and track is still
being written, no record is kept for its copies at all (`analysis.report.twin_recording`), so they
are answered again at every pass until it closes — the reason `redo_reason` names *which* window.

**Is it a defect?** No, and the tests here are what say so, in the order the questions come:

* the six owe, and the reason says which count moved;
* the redo **answers the same thing** — the arriving native window is another drive, so this is work
  redone over an unchanged answer, the price of asking the pairing question, not a wrong answer;
* the redo is **once**: the record now carries the new count, and the next sweep owes nothing (a rule
  that never converged would be the defect — that one is `test_v0335_repair_once.py`'s subject);
* the drives that must **not** be redone are not: the window with a twin, the native recording, a
  drive of another car and track, and a folder with no laps at all.

`tools/sweep_reasons.py` is the same answer for the drives on a PC, in one command; the last test
reads its output, so the tool cannot drift from the rule.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from analysis import theory
from analysis.report import page_report
from core import serve, verdicts, warm
from core import session as sessions
from ingest.synthetic import SyntheticTrack
from laps import facts as facts_mod
from laps import pb

#: The folder builders are `tests/test_g45_drive_pairing.py`'s — one fixture, not a second rule.
from test_g45_drive_pairing import _window

RING = SyntheticTrack("A Twin Ring", "GP", 1_400.0, 11, corners=8, corner_radius_m=25.0)
ELSEWHERE = SyntheticTrack("B Elsewhere Ring", "GP", 1_500.0, 12, corners=6, corner_radius_m=30.0)
DRY = {"label": "dry", "temp_band": "cold"}
UNKNOWN = {"label": "unknown"}

#: The driven laps of the 29th's drive — one drive, the game's own recording and the SimHub window
#: that recorded the same laps (`_window`'s pairing: same car and track, started four seconds apart).
LAPS = ((1, 62.0, "2026-11-29T20:01:02Z", True),
        (2, 61.4, "2026-11-29T20:02:03Z", True),
        (3, 61.8, "2026-11-29T20:03:05Z", True))
#: Two SimHub windows of the same car and track from other days, with their own laps: neither can
#: pair with a window that stopped on another clock with other times (`laps.pb._lapped_together`).
ALONE_A = ((1, 65.0, "2026-11-20T09:01:02Z", True),
           (2, 64.2, "2026-11-20T09:02:04Z", True))
ALONE_B = ((1, 66.0, "2026-11-21T09:01:02Z", True),
           (2, 65.2, "2026-11-21T09:02:04Z", True))
#: A **second** drive on the same car and track, days later: it cannot be the 29th's twin.
LATER = ((1, 64.0, "2026-12-05T09:01:04Z", True),
         (2, 63.5, "2026-12-05T09:02:07Z", True))
#: The laps of the drive of another car and track.
OTHER = ((1, 58.0, "2026-11-20T11:01:02Z", True),
         (2, 57.6, "2026-11-20T11:02:03Z", True))


def _clear() -> None:
    """Every cache that could hold an answer for a folder this test just moved."""
    from analysis import timeloss
    from laps.read import clear_cache

    clear_cache()
    timeloss.clear_caches()
    pb.forget()
    theory.forget()


@pytest.fixture(autouse=True)
def store(tmp_path):
    """Every store in this test's own folder — never the app folder's `.cache` (the isolation rule)."""
    previous = serve.SESSIONS_DIR
    theory.set_store_directory(tmp_path / "store" / "theory")     # also points `laps.facts` at tmp
    verdicts.set_directory(tmp_path / "store" / "verdicts")
    lame = warm.claim_directory()
    warm.set_claim_directory(tmp_path / "store" / "warm")
    try:
        yield tmp_path
    finally:
        theory.set_store_directory(None)
        verdicts.set_directory(None)
        warm.set_claim_directory(lame)
        serve.SESSIONS_DIR = previous
        _clear()


def _pool(base: Path) -> dict[str, Path | list[Path]]:
    """The pool the rule is asked about: one car and track, four windows of it, and another drive.

    * `native` — the game's own recording of the 29th, and `twin` — the SimHub window that recorded
      the same laps four seconds later, so the two pair and the copy's record **names** it;
    * `alone` — two SimHub windows of the same car and track from other days, with no native
      recording of their own drive in the pool: their records name **no** twin and carry the count 1;
    * `elsewhere` — a drive of another car and track, whose count is 0 and cannot move.
    """
    pool = base / "sessions"
    pool.mkdir(parents=True, exist_ok=True)
    native = _window(pool, laps=LAPS, source="native_ams2", date_utc="2026-11-29T20:00:22Z",
                     conditions=DRY, track=RING)
    twin = _window(pool, laps=LAPS, source="simhub", date_utc="2026-11-29T20:00:26Z",
                   conditions=UNKNOWN, track=RING)
    alone = [_window(pool, laps=laps, source="simhub", date_utc=when, conditions=UNKNOWN, track=RING)
             for laps, when in ((ALONE_A, "2026-11-20T09:00:00Z"), (ALONE_B, "2026-11-21T09:00:00Z"))]
    elsewhere = _window(pool, laps=OTHER, source="simhub", date_utc="2026-11-20T11:00:00Z",
                        conditions=UNKNOWN, track=ELSEWHERE)
    _clear()
    return {"pool": pool, "native": native, "twin": twin, "alone": alone,
            "elsewhere": elsewhere}


def _record(folder: Path) -> dict:
    path = facts_mod.drive_path(folder)
    assert path.is_file(), f"no drive record was written for {folder.name}"
    return json.loads(path.read_text(encoding="utf-8"))


def _owing(pool: Path) -> dict[str, str]:
    """`{folder name: the reason the sweep gives}` for the drives that owe an answer, right now."""
    out: dict[str, str] = {}
    for folder in sessions.list_session_folders(pool):
        reason = warm.redo_reason(folder)
        if reason is not None:
            out[folder.name] = reason
    return out


# --------------------------------------------------- 1. the six, and the rest of the pool
def test_a_new_drive_on_the_same_car_and_track_redoes_the_windows_that_named_no_twin(tmp_path) -> None:
    """The finding, in the small: two new native recordings arrive, four drives owe an answer.

    Two of them are the new drives themselves (no record yet, as any new drive); the other two are
    old SimHub windows of that car and track that their records could not pair with anything. The
    window whose record **names** its twin, that twin itself, and the drive of another car and track
    are not touched — which is why the sweep redid six of the rig's old drives and not the pool.
    """
    place = _pool(tmp_path / "pool")
    pool = place["pool"]
    alone = place["alone"]
    twin, native, elsewhere = place["twin"], place["native"], place["elsewhere"]

    first = warm.warm_laps(sessions.list_session_folders(pool), pause_s=0.0)
    assert first["of"] == 5, first                       # five drives, none with a record yet
    assert _owing(pool) == {}, _owing(pool)
    # the two shapes the rule reads: a copy that paired names its twin, one that did not names none
    assert _record(twin)["twin"] == native.name
    assert _record(twin)["natives"] is None
    for folder in alone:
        assert _record(folder)["twin"] is None, _record(folder)["twin"]
        assert _record(folder)["natives"] == 1, _record(folder)
    assert facts_mod.drive_twins(alone[0]) == 1

    # the answers the two windows print now — the redo may not change them
    before = {folder.name: page_report(folder) for folder in alone}

    # two new native recordings of the same car and track, days later: neither is either window's twin
    arrived = [_window(pool, laps=LATER, source="native_ams2", date_utc=when, conditions=DRY,
                       track=RING)
               for when in ("2026-12-05T09:00:00Z", "2026-12-06T09:00:00Z")]
    _clear()
    assert facts_mod.drive_twins(alone[0]) == 3

    owing = _owing(pool)
    assert set(owing) == {folder.name for folder in alone} | {folder.name for folder in arrived}, (
        f"the sweep owes {sorted(owing)}: it must owe the two windows that named no twin, the two "
        f"new drives, and nothing else")
    for folder in alone:
        assert owing[folder.name] == ("3 native recordings of this car and track now, and its record "
                                      "was built beside 1 native recording"), owing[folder.name]
        assert folder.name not in (twin.name, native.name, elsewhere.name)
    for folder in arrived:
        assert owing[folder.name] == "there is no record of it yet", owing[folder.name]
    assert warm.redo_reason(twin) is None, "a window that names its twin follows that folder only"
    assert warm.redo_reason(native) is None, "a native recording's own count is 0 and cannot move"
    assert warm.redo_reason(elsewhere) is None, "a drive of another car and track was redone"

    # the sweep does them, and each old window's answer is what it was: the arriving recordings are
    # other drives, so this is the price of asking the pairing question, not a changed answer
    second = warm.warm_laps(sessions.list_session_folders(pool), pause_s=0.0)
    assert second["of"] == 4, second
    assert second["done"] == 4, second
    for folder in alone:
        assert page_report(folder) == before[folder.name], (
            f"{folder.name}'s answer changed although no native recording of its drive arrived")
        assert _record(folder)["natives"] == 3, _record(folder)["natives"]
        assert _record(folder)["twin"] is None, _record(folder)["twin"]

    # ...and it is once: the records carry the new count, so the next sweep owes nothing
    assert _owing(pool) == {}, _owing(pool)
    third = warm.warm_laps(sessions.list_session_folders(pool), pause_s=0.0)
    assert third["of"] == 0, third
    assert third["done"] == 0, third


# ------------------------------------------- 2. the same fact while the new drive is still open
def test_a_native_recording_being_written_keeps_no_record_for_its_copies(tmp_path) -> None:
    """The other half of the same fact: no record is kept for a copy while its track's native records.

    `analysis.report.page_report` answers the copy and stores nothing until that window closes, so
    the copy owes an answer at every pass — and the reason must say which recording is holding it,
    or a person reads "there is no record of it yet" and looks for a write that is deliberately not
    made.
    """
    place = _pool(tmp_path / "pool")
    pool = place["pool"]
    native = place["native"]
    folder = place["alone"][0]
    (Path(native) / "session.inprogress").write_text("", encoding="utf-8")
    facts_mod.forget_drive(folder)                      # a window with nothing stored yet
    _clear()

    answered = page_report(folder)
    assert answered.get("laps") is not None, answered
    assert not facts_mod.drive_path(folder).is_file(), (
        "a record was kept while a native recording of the same car and track was still being written")
    reason = warm.redo_reason(folder)
    assert reason == (f"a native recording of its car and track is still being written "
                      f"({Path(native).name}), so its answer is not kept yet"), reason
    assert facts_mod.drive_state(folder)["stored"] is False

    os.remove(Path(native) / "session.inprogress")      # the window closes
    _clear()
    page_report(folder)
    assert facts_mod.drive_path(folder).is_file(), "the record was not kept after the window closed"
    assert warm.redo_reason(folder) is None, warm.redo_reason(folder)


# ------------------------------------------------------ 3. the other three reasons, and no-lap
def test_the_reason_names_the_rule_that_changed_and_a_folder_with_no_lap_owes_nothing(tmp_path) -> None:
    """The other ways a drive owes an answer keep their own sentence, and no-lap is not one of them.

    A drive whose own files moved is redone for that reason (a lap rewritten); a folder with no lap
    file can never be given a record, so it owes nothing at all and must never be in the sweep's
    `pending` set — that is the rule that made a 90-drive pool never converge (`redo_reason`).
    """
    place = _pool(tmp_path / "pool")
    pool = place["pool"]
    elsewhere = place["elsewhere"]
    warm.warm_laps(sessions.list_session_folders(pool), pause_s=0.0)
    assert warm.redo_reason(elsewhere) is None

    lap = sorted(facts_mod.laps_of(elsewhere))[0]
    path = facts_mod.laps_of(elsewhere)[lap]
    stat = path.stat()
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))
    _clear()
    assert warm.redo_reason(elsewhere) == "its own files have changed since it was built", \
        warm.redo_reason(elsewhere)
    page_report(elsewhere)
    assert warm.redo_reason(elsewhere) is None

    empty = pool / "2026-12-09_1051_ams2_one-row"
    empty.mkdir()
    (empty / "session.json").write_text(json.dumps({"game": "AMS2", "track": "Ring", "car": "F",
                                                    "layout": "GP", "source": "native_ams2",
                                                    "laps": []}), encoding="utf-8")
    (empty / "laps").mkdir()
    assert facts_mod.laps_of(empty) == {}
    assert warm.redo_reason(empty) is None, "a folder with no lap file must owe nothing"
    assert warm.warm_laps(sessions.list_session_folders(pool), pause_s=0.0)["of"] == 0


# --------------------------------------------------------------- 4. the tool cannot drift from it
def test_the_tool_prints_the_same_answer_for_every_drive(tmp_path, capsys) -> None:
    """`python -m tools.sweep_reasons` reads `redo_reason`; its lines are the answer a person pastes.

    The rig step for the finding is this command: it names every drive, the native recordings of its
    car and track, the twin its record names, and the reason the sweep gives — so the six can be
    read off the driver's own pool instead of argued about.
    """
    from tools import sweep_reasons

    place = _pool(tmp_path / "pool")
    pool = place["pool"]
    alone = place["alone"]
    warm.warm_laps(sessions.list_session_folders(pool), pause_s=0.0)
    for when in ("2026-12-05T09:00:00Z", "2026-12-06T09:00:00Z"):
        _window(pool, laps=LATER, source="native_ams2", date_utc=when, conditions=DRY, track=RING)
    _clear()

    assert sweep_reasons.main(["--pool", str(pool)]) == 0
    printed = capsys.readouterr().out
    assert f"sessions: {pool}" in printed
    for folder in alone:
        assert folder.name in printed
        assert ("the sweep works it out again: 3 native recordings of this car and track now, "
                "and its record was built beside 1 native recording") in printed
        assert f"owes: {folder.name}" in printed
    assert f"its record names {Path(place['native']).name}" in printed, (
        "the window whose record names its twin does not say so")
    assert "7 drives: 4 owe the sweep an answer, 3 do not" in printed, printed[-400:]
