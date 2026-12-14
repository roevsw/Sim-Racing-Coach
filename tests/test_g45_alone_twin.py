"""The v0.3.23 fault from the other side: a drive laid out **alone** must not find a twin it has not got.

THE FAULT THE RIG REPORTED (v0.3.23; asked again by the 2026-12-09 ruling). One evening of
Nordschleife driving is on disk as two windows of one drive: the game's own native recording
(`…_1438_ams2_…`) and the SimHub one (`…_1437_automobi_…`). `laps.pb` lets the **native** window
answer laps of the SimHub copy — that is the point of pairing them, and on its own it is right. What
the rig read was the other way round: a drive laid out **alone**, with no native recording anywhere
beside it, still printed the verdict the twin states. A drive with nothing beside it must be answered
by itself.

WHY IT HAPPENED, AND WHY A FILE OF ITS OWN PINS IT. `laps.facts` keeps a drive's page answer in one
record (`_drive.json`) **named by the drive's identity** — its folder name plus the `date_utc` it was
recorded with — and keyed on the sizes and mtimes of its own `session.json`, `raw.csv.gz` and every
lap. A copy carries all of those unchanged (`shutil.copy2` preserves a size and an mtime, which is
exactly what a copy or an import writes), so two pools that hold one drive share one record and the
answer to "has this drive a twin?" is decided by whichever pool built the record. That answer reaches
the pages through `analysis.report.page_report` and never through `core.session.summary`, which is why
a page and the folder's own build can disagree — the shape the rig saw.

`tests/test_g45_k2_k3_k4.py::test_a_copy_of_a_drive_is_answered_about_itself_not_about_its_name` pins
the name collision between two `sessions\\` folders. This file pins the three moves a driver's own
folder really makes, each inside **one** pool:

* the twin **goes** — deleted, imported elsewhere, a folder moved: the drive is alone again and no
  merged sentence may survive in the kept record;
* the twin **appears** beside a drive that was answered alone: the answer is redone;
* a record built beside a twin is not the answer of a copy laid out alone under the same name.

The 2026-12-09 ruling fixes the shape of the first two: the record names the twin folder it used
(`"twin": <folder name or null>`) and is redone only when that twin appears or goes — so a restart
with nothing changed writes not one byte (`tests/test_v0335_repair_once.py` pins that side). Both
directions are asserted here, on the answer a page prints **and** on the record's own name for the
twin, because a merged answer that is kept is the same defect whether it is printed or not.

**What this file does not read.** `test_g45_k2_k3_k4.py`'s `_rig_pair` builds the rig's 14:38
*fragment* — 1.970 s of an out-lap — to pin K3 and K4, and that file is edited by the same release.
Here the twin is built from the 14:37 drive's own rows, which is all "one drive, two windows" needs:
`laps.pb._verdict` pairs one native and one SimHub window of the same car/track/layout whose
`date_utc` is 60 s apart (`SAME_DRIVE_S` is 180 s), and the twin states the game's flag for the laps
the SimHub window recorded. Nothing below asserts a lap *time*, so the rig's own copy of the drive
answers the same way whatever the driver has kept of it.
"""

from __future__ import annotations

import json
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from real_drives import drive, needs

from analysis import theory
from analysis.report import build_report, page_report
from core import session as sessions
from laps import facts, pb
from laps.classify import REASON_LABELS, VALIDITY_NOT_KNOWN

#: the rig's 14:37 SimHub window — the drive the v0.3.23 report was about
NURB_1437 = drive("2026-11-29_1437_automobi_nurburgring-2020_formula-hitech-gen1-model3")

reason_missing = "the 14:37 SimHub Nurburgring recording is in neither sessions/ nor .scratch/"

#: what a lap reads when the record states the game rejected it
GAME_INVALID = REASON_LABELS["game_invalid"]


@pytest.fixture(autouse=True)
def fresh(tmp_path_factory):
    """A store of this test's own, and every in-memory cache dropped before and after.

    A drive's record is named by the drive's identity, so two tests that both lay the 14:37 drive out
    would answer from one record — correct, since it is one drive, but it would also hide the very
    question this file asks (was the record redone when the pool moved?). `laps.facts.set_directory`
    after `theory.set_store_directory` gives each test its own record store; `_restarted()` is what a
    restart leaves behind.
    """
    theory.set_store_directory(tmp_path_factory.mktemp("grids"))
    facts.set_directory(tmp_path_factory.mktemp("facts"))
    yield
    _restarted()


def _restarted() -> None:
    """Drop everything a restart drops — the drive's record on disk is what survives it.

    `laps.pb`'s corpora, folds, native indexes and per-folder answers, `laps.read`'s lap cache, the
    time-loss caches, the measured grids and `laps.facts`' in-memory records. Nothing here unlinks a
    record: a restart must answer from what the last run left, which is the whole question.
    """
    from analysis import timeloss
    from laps.read import clear_cache

    clear_cache()
    timeloss.clear_caches()
    pb.forget()
    theory.forget()
    facts.forget(memory_only=True)


def _pool(base: Path) -> Path:
    """The rig's 14:37 drive laid out **alone**: `<base>/sessions/<its name>`, and nothing beside it.

    Copied with `shutil.copytree` (which is `copy2`: the bytes *and* the mtimes), because that is what
    a copy or an import writes and what makes two pools of one drive share the store.
    """
    source = Path(NURB_1437)
    target = base / "sessions" / source.name
    target.parent.mkdir(parents=True)
    shutil.copytree(source, target)
    return target


def _twin_of_name(folder: Path) -> str:
    """The name of the native window that sits beside `folder` in the rig's own `sessions\\`."""
    twin = folder.name.replace("1437_automobi", "1438_ams2")
    return twin if twin != folder.name else f"1438_ams2_{folder.name}"


def _put_twin(folder: Path) -> Path:
    """Put the drive's **native** window beside it — the same drive, one minute later, the game's flag.

    It is a second window of one recording, which is what `laps.pb` pairs: the same car, track and
    layout, a `date_utc` 60 s after the SimHub window's (`SAME_DRIVE_S` is 180 s), and the same laps
    on the same clock from the same rows. What it adds is the one thing a SimHub window cannot state:
    the game's own verdict. Lap 2 is the lap the game rejected, so the copy's answer for it can only
    come from here; every other lap is accepted.
    """
    twin = folder.parent / _twin_of_name(folder)
    shutil.copytree(folder, twin)
    meta = json.loads((folder / "session.json").read_text(encoding="utf-8"))
    meta["source"] = "native_ams2"
    #: the window opened a minute after the SimHub one, whatever clock this copy of the drive keeps
    #: (`SAME_DRIVE_S` is 180 s; past it `_verdict` falls back to the laps' own ends, which tie too)
    try:
        opened = datetime.strptime(str(meta.get("date_utc") or ""), "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        opened = datetime(2026, 11, 29, 14, 37, 12)
    meta["date_utc"] = (opened + timedelta(seconds=60)).strftime("%Y-%m-%dT%H:%M:%SZ")
    for entry in meta.get("laps") or []:
        entry["valid"] = int(entry.get("number") or 0) != 2
    (twin / "session.json").write_text(json.dumps(meta), encoding="utf-8")
    channels_path = twin / "channels.json"
    if channels_path.is_file():
        channels = json.loads(channels_path.read_text(encoding="utf-8"))
        channels["source"] = "native_ams2"
        channels_path.write_text(json.dumps(channels), encoding="utf-8")
    return twin


def _rows(folder: Path) -> dict[int, dict]:
    """One folder's own answer — the rows History and the Session tab are built from."""
    return {int(row["number"]): row for row in sessions.summary(folder)["lap_details"]}


def _page_rows(folder: Path) -> dict[int, dict]:
    """The rows the **pages** print — `page_report`, the function every tab asks first."""
    return {int(lap["number"]): lap for lap in page_report(folder)["laps"]}


def _named_twin(folder: Path) -> str | None:
    """The twin the drive's kept record says it used: its folder name, or `None` for no twin.

    Read from the record itself (`laps.facts.drive_path`) and from `facts.drive_state`, so a store
    that answers with the name on the outside is not a different answer: a record may carry it at the
    top level or inside the key it was built under, and a store that keeps a path rather than a name
    is read by the name the ruling asks for.
    """
    try:
        payload = json.loads(facts.drive_path(folder).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        payload = {}
    if not isinstance(payload, dict):
        payload = {}
    key = payload.get("key") if isinstance(payload.get("key"), dict) else {}
    state = facts.drive_state(folder, allow_stale=True)
    for holder in (state, payload, key):
        value = holder.get("twin") if isinstance(holder, dict) else None
        if isinstance(value, str) and value:
            return Path(value).name
    return None


def _alone_rows(rows: dict[int, dict]) -> bool:
    """Is every row of this answer the sentence of a SimHub lap nothing answers?"""
    return all(row.get("validity_known") is False for row in rows.values()) and all(
        row.get("validity_text") == VALIDITY_NOT_KNOWN
        for row in rows.values() if row.get("valid"))


# ------------------------------------------------------------------------------------ the rig's own
@needs(NURB_1437, reason_missing)
def test_a_record_built_beside_a_twin_is_not_the_answer_of_a_drive_laid_out_alone(tmp_path) -> None:
    """v0.3.23: the same bytes in a sessions folder of their own must not be answered by the twin.

    The folder with the native window beside it is answered and **kept** first — the merged answer,
    the game's flag on the laps the two windows share — and then the same bytes are laid out alone:
    same folder name, same `date_utc`, the same sizes and mtimes, so the record is the same record
    for both pools by the store's own naming. It must not answer for the second pool. Alone, the
    recording states nothing about the game's verdict, so the laps read `validity not known`, no row
    names a recording, and the page prints no lap the twin could have answered.
    """
    beside = _pool(tmp_path / "beside")
    twin = _put_twin(beside)
    _restarted()
    merged = _page_rows(beside)                     # the answer is built and kept here
    assert all(row["validity_known"] is True for row in merged.values()), merged
    assert GAME_INVALID in {row["validity_text"] for row in merged.values()}, merged
    # the drive's own rows name the recording that answered them (the page's do not carry the name)
    assert {row["record_session_id"] for row in _rows(beside).values()} == {twin.name}, _rows(beside)

    alone = tmp_path / "alone" / "sessions" / beside.name
    alone.parent.mkdir(parents=True)
    shutil.copytree(beside, alone)                  # the bytes and the mtimes, nothing beside it
    assert alone.name == beside.name and alone != beside
    # the record is named by the drive's identity, and a copy carries it unchanged: this is the collision
    assert facts.drive_identity(alone) == facts.drive_identity(beside)
    assert ((alone / "session.json").stat().st_mtime_ns
            == (beside / "session.json").stat().st_mtime_ns), "the fixture does not collide"
    _restarted()

    # 1. the page: the answer the driver actually sees, and what the folder itself builds must agree
    printed = _page_rows(alone)
    built = {int(lap["number"]): lap for lap in build_report(alone)["laps"]}
    assert printed.keys() == built.keys()
    assert [(row["validity_text"], row["validity_known"]) for row in printed.values()] \
        == [(row["validity_text"], row["validity_known"]) for row in built.values()], (
        "the page of the drive laid out alone was answered by the twin beside another folder")

    # 2. and the HTML, which is where the rig read it
    from core import serve

    previous = serve.SESSIONS_DIR
    serve.SESSIONS_DIR = alone.parent
    try:
        page = serve.session_page(alone.name, tab="session")
    finally:
        serve.SESSIONS_DIR = previous
    assert VALIDITY_NOT_KNOWN in page
    if GAME_INVALID not in {row["validity_text"] for row in built.values()}:
        # (a drive whose own rows state a rejection may print that sentence honestly; then only the
        # row-for-row answer above can tell the twin's verdict from the drive's own)
        assert GAME_INVALID not in page, "the page printed the verdict of a twin the folder has not got"

    # 3. the drive's own answer, and the rule that finds no record for it
    rows = _rows(alone)
    assert rows and _alone_rows(rows), rows
    assert not any(row.get("record_session_id") for row in rows.values()), "the answer names a twin"
    assert pb.record_laps(alone, folders=sessions.list_session_folders(alone.parent)) is None



# ---------------------------------------------------------------------------- the twin appears, goes
@needs(NURB_1437, reason_missing)
def test_a_drive_laid_out_alone_is_answered_again_when_its_twin_appears(tmp_path) -> None:
    """The ruling's first direction: the answer is redone when the twin **appears**.

    A drive answered alone has a kept record that says "no twin". Put the native window beside it and
    the same visit must be answered by the record — the game's flag, the twin's name on every lap —
    because that twin is now in the pool. A second visit with nothing changed writes not one byte.
    """
    folder = _pool(tmp_path)
    alone = _page_rows(folder)                       # answered and kept first, with nothing beside it
    assert _alone_rows(alone), alone

    twin = _put_twin(folder)
    _restarted()
    merged = _page_rows(folder)
    assert merged.keys() == alone.keys()
    assert all(row["validity_known"] is True for row in merged.values()), (
        "the twin that appeared beside the drive did not answer it")
    assert {row["record_session_id"] for row in _rows(folder).values()} == {twin.name}, _rows(folder)
    if 2 in merged:                                  # the lap the game rejected, and only it
        assert merged[2]["valid"] is False and merged[2]["validity_text"] == GAME_INVALID, merged[2]

    # a revisit with nothing changed is answered from the kept record, byte for byte
    stamp = facts.drive_path(folder).stat().st_mtime_ns
    assert _page_rows(folder) == merged
    assert facts.drive_path(folder).stat().st_mtime_ns == stamp, (
        "a visit with no twin appearing or going rewrote the drive's record")


@needs(NURB_1437, reason_missing)
def test_a_twin_that_goes_leaves_no_merged_answer_behind(tmp_path) -> None:
    """The ruling's second direction: the answer is redone when the twin **goes** — across a restart.

    The merged answer is built and kept, then the native window is taken out of the pool. A restart
    keeps only the drive and its record, so `drive_state` is exactly the question the sweep asks: it
    must call that record **not fresh** (not *wrong* — a page that asks for a stale answer still gets
    one while the sweep runs), and the next page must answer the drive alone again.
    """
    folder = _pool(tmp_path)
    twin = _put_twin(folder)
    _restarted()
    merged = _page_rows(folder)
    assert all(row["validity_known"] is True for row in merged.values()), merged

    shutil.rmtree(twin)
    _restarted()

    # 1. the sweep's own question, asked before any page touches the record — it was built with the
    # twin and the pool has none, so it is not this drive's answer any more (`allow_stale` still
    # answers with it while the sweep runs; that is `core.serve`'s call, not this one's)
    state = facts.drive_state(folder)
    assert state["fresh"] is False, (
        "a record built with a twin is still called fresh in a pool that has none")
    assert state["stored"] is True, "the record was thrown away instead of redone"

    # 2. the page, after a restart, with the twin gone: the answer is the drive's own again
    back = _page_rows(folder)
    assert back.keys() == merged.keys()
    assert _alone_rows(back), ("the merged answer survived the twin's removal:\n"
                               f"{ {n: (r['validity_text'], r['validity_known']) for n, r in back.items()} }")
    assert not any(row.get("record_session_id") for row in back.values())
    assert _rows(folder).keys() == back.keys() and _alone_rows(_rows(folder))

    # 3. a second restart keeps that answer
    _restarted()
    assert facts.drive_state(folder)["fresh"] is True
    kept = facts.drive_path(folder).stat().st_mtime_ns
    assert _alone_rows(_page_rows(folder))
    assert _named_twin(folder) is None
    assert facts.drive_path(folder).stat().st_mtime_ns == kept, (
        "a restart with nothing changed rewrote the drive's record")


@needs(NURB_1437, reason_missing)
def test_the_kept_record_names_the_twin_it_used_and_names_none_without_one(tmp_path) -> None:
    """The ruling's own record: `"twin": <folder name or null>`, and the name moves with the pool.

    The three tests above are the answer a page prints and ask nothing about the record's shape. This
    one asks the record itself, because the ruling names it — *"the record names the twin folder it
    used, and the answer is redone only when that twin appears or goes"* — and a store that cannot say
    which twin it answered for cannot say when it must be redone. A restart with nothing changed keeps
    the record and the name it wrote.
    """
    folder = _pool(tmp_path)
    _page_rows(folder)                               # answered, and kept, with nothing beside it
    assert _named_twin(folder) is None, "a drive with no native window beside it named a twin"

    twin = _put_twin(folder)
    _restarted()
    _page_rows(folder)                               # redone: the twin appeared
    assert _named_twin(folder) == twin.name

    kept = facts.drive_path(folder).stat().st_mtime_ns
    _restarted()
    _page_rows(folder)                               # a restart with nothing changed
    assert _named_twin(folder) == twin.name
    assert facts.drive_path(folder).stat().st_mtime_ns == kept, (
        "a restart with nothing changed rewrote the drive's record")

    shutil.rmtree(twin)
    _restarted()
    assert facts.drive_state(folder)["fresh"] is False
    _page_rows(folder)                               # redone: the twin went
    assert _named_twin(folder) is None
