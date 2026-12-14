"""The drive record names the twin it used, and is redone only when that twin appears or goes (G45).

**The defect** (v0.3.35, the release's item 4/7/8 note and the person's ruling). A drive's page record
(`laps.facts.write_drive`, `_drive.json` in the drive's store folder) is keyed on `facts.drive_key`:
`session.json`, `raw.csv.gz` and every lap file. But the answer inside it is **two folders'** —
`laps.pb.record_answers` merges the native recording's validity and weather into a SimHub copy's laps.
`d366f6b` then named the store by the drive's **identity** (`name + date_utc`), so a copy of the 14:37
drive laid out *alone* and the same copy beside its 14:38 twin shared one `_drive.json`, and one
layout's answer was served to the other: four `validity not known` rows that should have been there,
nowhere (`tests/test_g45_k2_k3_k4.py`'s copy test fails on that commit).

**The ruling**, verbatim: *"take your option (a). The record names the twin folder it used, and the
answer is redone only when that twin appears or goes. G45's answer must not change."*

So `write_drive` stores `"twin"` — the native folder's name, from `laps.pb.record_copy`, the same rule
that merged the answer — and `drive_key` carries `"twins"`: the number of native windows of this
drive's car/track/layout in its pool, from `laps.pb.native_windows` (`_native_index`, the index the
pairing itself uses). A native window added or removed moves it; a new SimHub drive of the same track
does not; nothing else does. `drive_state` treats a different count as **not fresh**, never as wrong.

What this file pins, on synthetic windows so it runs on any machine:

* the record **names the twin it used**, and a native drive's own record names none;
* a **restart with no twin appearing or going redoes nothing** — the second sweep is `of 0` and not a
  byte of the store moves (the rule `tests/test_v0335_repair_once.py` states for a filled store, here
  with a copy whose record depends on a folder beside it);
* a twin that **appears** or **goes** makes the record not fresh and not wrong: `allow_stale=True`
  still answers with it while the sweep redoes it, and the redo is the merged (or the alone) answer,
  naming the twin it now used;
* the count is of **native windows**: a new SimHub drive of the same track moves nothing, while a
  native window on that track does — the coarse half of the count, which costs a redo and never a
  wrong answer.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

import pytest

from analysis import theory
from analysis.report import page_report
from core import serve, verdicts, warm
from core import session as sessions
from ingest.synthetic import SyntheticTrack
from laps import facts as facts_mod
from laps import pb

#: The rig's evening in miniature: one native window and the SimHub window that recorded its laps. The
#: folder builders are the ones `test_g45_native_answers.py` uses — one fixture, not a second rule.
from test_g45_drive_pairing import _window

RING = SyntheticTrack("A Twin Ring", "GP", 1_400.0, 11, corners=8, corner_radius_m=25.0)
DRY = {"label": "dry", "temp_band": "cold"}
UNKNOWN = {"label": "unknown"}

#: The drive's three laps, `(lap, time_s, written at, valid)` — what its `session.json` states.
LAPS = ((1, 62.0, "2026-11-29T20:01:02Z", True),
        (2, 61.4, "2026-11-29T20:02:03Z", True),
        (3, 61.8, "2026-11-29T20:03:05Z", False))
#: A **second drive** on the same car/track/layout, a day later (the SimHub window that is not this one).
OTHER = ((1, 64.0, "2026-11-30T09:01:04Z", True),
         (2, 63.5, "2026-11-30T09:02:07Z", True))


# --------------------------------------------------------------------------------- the test's own stores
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


# -------------------------------------------------------------------------------------------- the fixture
def _pair(base: Path, *, beside: bool = True) -> dict[str, Path]:
    """A native window and the SimHub window that recorded the same laps — the rig's 14:37/14:38 shape.

    The SimHub window is a **copy** of the native folder (same laps, same save times, `copytree` keeps
    the mtimes) with the two things that make it the other window: `source: simhub`, and no
    `lap_valid` channel (the R5 default the rig's 14:37 folder has), so its own rows state
    `validity not known` until the native recording's verdict is merged into them. The two `date_utc`
    are 4 s apart, inside `pb.SAME_DRIVE_S`, so `laps.pb` pairs them "started together" and their
    same-numbered laps are the same physical lap.

    `beside=False` builds the native in `base/"held"` instead of the pool: the same drive laid out
    **alone**, which is the layout the defect was found in. `_move` puts it in or takes it out.
    """
    pool = base / "sessions"
    pool.mkdir(parents=True, exist_ok=True)
    held = base / "held"
    held.mkdir(parents=True, exist_ok=True)
    native = _window(pool if beside else held, laps=LAPS, source="native_ams2",
                     date_utc="2026-11-29T20:00:22Z", conditions=DRY, track=RING)
    twin = pool / f"{native.name}-2"
    shutil.copytree(native, twin)
    meta = json.loads((twin / "session.json").read_text(encoding="utf-8"))
    meta["source"] = "simhub"
    meta["date_utc"] = "2026-11-29T20:00:26Z"
    for lap in meta.get("laps") or []:
        lap["conditions"] = dict(UNKNOWN)
    (twin / "session.json").write_text(json.dumps(meta), encoding="utf-8")
    channels = json.loads((twin / "channels.json").read_text(encoding="utf-8"))
    channels["source"] = "simhub"
    channels.pop("lap_valid", None)                  # the R5 default, as the rig's 14:37 drive has it
    (twin / "channels.json").write_text(json.dumps(channels), encoding="utf-8")
    _clear()
    folders = sessions.list_session_folders(pool)
    found = pb.record_copy(twin, folders=folders)
    if beside:
        assert found is not None and found[0] == native, (
            "the fixture is not one drive: `laps.pb` does not pair the copy with its native window",
            found)
    else:
        assert found is None, ("the alone layout paired with something", found)
    return {"base": base, "pool": pool, "native": native, "twin": twin, "held": held}


def _move(folder: Path, into: Path) -> Path:
    """Put a window into another sessions folder (or take it out of the pool) and forget every cache."""
    target = into / folder.name
    shutil.move(str(folder), str(target))
    _clear()
    return target


def _record(folder: Path) -> dict:
    """The drive record as the store holds it: the twin it names, the key it carries, the answer."""
    path = facts_mod.drive_path(folder)
    assert path.is_file(), f"no drive record was written for {folder.name}"
    return json.loads(path.read_text(encoding="utf-8"))


def _rows(folder: Path) -> dict[int, dict]:
    return {int(row["number"]): row for row in sessions.summary(folder)["lap_details"]}


def _tree(root: Path) -> dict[str, tuple[int, int, str]]:
    """Every file under a root with size, mtime and a hash — "nothing was written", proved."""
    out: dict[str, tuple[int, int, str]] = {}
    for path in sorted(root.rglob("*")):
        if path.is_file() and path.name != "session.lock":
            stat = path.stat()
            out[path.relative_to(root).as_posix()] = (
                stat.st_size, stat.st_mtime_ns, hashlib.sha256(path.read_bytes()).hexdigest()[:16])
    return out


# -------------------------------------------------------------------- 1. the record names the twin it used
def test_the_record_names_the_twin_it_used(tmp_path) -> None:
    """A copy's record says which native folder answered it; a native drive's own record names none.

    The name is `laps.pb.record_copy`'s own answer — the rule that merged the validity into the lap
    rows — so the store cannot say the answer came from a folder the page does not name.
    """
    pair = _pair(tmp_path / "pool")
    twin, native = pair["twin"], pair["native"]
    page_report(twin)
    record = _record(twin)
    assert record["twin"] == native.name, record["twin"]
    # LOCAL FIX L26 (rig 2026-12-10): no twin count in the key; a record with no twin keeps `natives`
    assert "twins" not in record["key"] and record["natives"] is None, record["key"]
    state = facts_mod.drive_state(twin)
    assert state["fresh"] is True and state["twin"] == native.name, state
    # the answer itself is the merged one — G45's answer, unchanged: every lap's validity is known
    assert all(row["validity_known"] for row in _rows(twin).values()), \
        {number: row.get("validity_known") for number, row in _rows(twin).items()}
    # a native folder is its own record and merges nothing: no twin, and a count that cannot move
    page_report(native)
    own = _record(native)
    assert own["twin"] is None, own["twin"]
    assert own["natives"] == 0, own.get("natives")


# -------------------------------------------------------------- 2. a restart with no twin moving redoes nothing
def test_a_restart_with_no_twin_moving_redoes_nothing(tmp_path) -> None:
    """The rig's item 1 must not come back through the twin: a second sweep is `of 0`, and writes nothing.

    The copy's record depends on a folder **beside** it, so this is the case where a key that moved for
    any reason at all would redo the drive on every start — the rig's thirteen minutes.
    """
    pair = _pair(tmp_path / "pool")
    folders = sessions.list_session_folders(pair["pool"])
    first = warm.warm_laps(folders, pause_s=0.0)
    assert first["of"] >= len(folders), first
    assert _record(pair["twin"])["twin"] == pair["native"].name
    containers = facts_mod.directory()
    flat = verdicts.directory()
    before = (_tree(containers) if containers.is_dir() else {},
              _tree(flat) if flat.is_dir() else {})
    assert before[0], "the first sweep stored no container; the test would prove nothing"
    second = warm.warm_laps(folders, pause_s=0.0)
    assert second["of"] == 0, f"the second sweep still owes {second['of']} drive(s): {second}"
    assert second["done"] == 0, second
    after = (_tree(containers) if containers.is_dir() else {},
             _tree(flat) if flat.is_dir() else {})
    changed = sorted(name for name in after[0] if before[0].get(name) != after[0][name])
    assert not changed, f"the second sweep rewrote {len(changed)} file(s): {changed[:4]}"
    assert after[1] == before[1], "the second sweep rewrote a flat verdict answer"


# ------------------------------------------------- 3. a twin that appears or goes: not fresh, never wrong
def test_a_twin_appearing_or_going_is_a_reason_to_redo_and_never_a_wrong_answer(tmp_path) -> None:
    """The person's rule, both ways: the answer is redone when the twin appears or goes, and G45's
    answer is what a page prints before and after.

    * alone: no twin named, and every lap `validity not known` (nothing states the game's verdict);
    * the twin put into the pool: the record is **not fresh** — the sweep owes the drive — but the
      stored answer is still served to a page (`allow_stale=True`), and the redo is the merged answer,
      naming the twin it used;
    * the twin taken out again: not fresh again, and the redo is the alone answer — no stale merged
      answer survives.
    """
    pair = _pair(tmp_path / "pool", beside=False)
    twin, native = pair["twin"], pair["native"]
    page_report(twin)                                   # the alone answer, stored
    assert _record(twin)["twin"] is None
    assert _record(twin)["natives"] == 0
    assert all(not row["validity_known"] for row in _rows(twin).values()), \
        {number: row.get("validity_not_known") for number, row in _rows(twin).items()}
    assert pair["native"].parent != pair["pool"], "the fixture is not the alone layout"

    native = _move(native, pair["pool"])                # the twin appears
    state = facts_mod.drive_state(twin)
    assert state["stored"] is True and state["fresh"] is False, state
    assert state["report"] is None, "a strict read answered with a record whose pool moved"
    stale = facts_mod.drive_state(twin, allow_stale=True)
    assert stale["report"] is not None, "a page lost the answer it had while the sweep redoes it"
    assert stale["twin"] is None, stale["twin"]
    page_report(twin)                                   # ...and the redo is the merged answer
    assert _record(twin)["twin"] == native.name
    assert _record(twin)["natives"] is None
    assert all(row["validity_known"] for row in _rows(twin).values())

    _move(native, pair["held"])                         # the twin goes
    state = facts_mod.drive_state(twin)
    assert state["stored"] is True and state["fresh"] is False, state
    assert facts_mod.drive_state(twin, allow_stale=True)["report"] is not None
    page_report(twin)
    assert _record(twin)["twin"] is None, "a stale merged answer survived the twin's removal"
    assert _record(twin)["natives"] == 0
    assert all(not row["validity_known"] for row in _rows(twin).values()), \
        "the merged answer outlived the twin that stated it"


# ------------------------------------------------------------------- 4. what the count is, and what it is not
def test_a_new_simhub_drive_of_the_same_track_moves_nothing(tmp_path) -> None:
    """The count is of **native** windows: a new SimHub drive of the same car/track/layout is not one.

    The rig adds SimHub drives all evening; if each of them moved every record's key, the warm-up
    would redo the evening's drives every time the driver started the game.
    """
    pair = _pair(tmp_path / "pool")
    page_report(pair["twin"])
    record = _record(pair["twin"])
    assert facts_mod.drive_state(pair["twin"])["fresh"] is True
    _window(pair["pool"], laps=OTHER, source="simhub", date_utc="2026-11-30T09:00:00Z",
            conditions=UNKNOWN, track=RING)
    _clear()
    state = facts_mod.drive_state(pair["twin"])
    assert state["fresh"] is True, "a new SimHub drive of the same track moved a record's key"
    assert _record(pair["twin"]) == record, "a record of another drive rewrote this one"


def test_a_native_window_of_another_drive_does_not_move_a_record_that_has_its_twin(tmp_path) -> None:
    """The coarse half, stated so it is not read as a fault: a **native** window on the track moves it.

    The key counts native windows of the car/track/layout, because deciding whether a new one is
    *this* drive's record costs a summary per window and the pairing is `laps.pb`'s (`DRIVE_LAPS`
    laps compared on the clock). The cost of the coarse count is a redo, never a wrong answer: the
    redo pairs the windows afresh and stores the answer it measured.
    """
    pair = _pair(tmp_path / "pool")
    page_report(pair["twin"])
    assert facts_mod.drive_state(pair["twin"])["fresh"] is True
    page_report(pair["native"])
    merged = _record(pair["twin"])
    assert merged["twin"] == pair["native"].name
    # a native window of another drive on the same car/track/layout, a day later
    _window(pair["pool"], laps=OTHER, source="native_ams2", date_utc="2026-11-30T09:00:00Z",
            conditions=DRY, track=RING)
    _clear()
    assert facts_mod.drive_twins(pair["twin"]) == 2
    state = facts_mod.drive_state(pair["twin"])
    # LOCAL FIX L26 (rig 2026-12-10, the driver's decision): a record that names its twin follows that
    # twin only. Another drive on the same track left it alone — on the rig one new drive had marked 42.
    assert state["fresh"] is True and state["stored"] is True, state
    # ...and a redo would still answer the same thing: the new window is not this drive's record
    facts_mod.forget_drive(pair["twin"])
    page_report(pair["twin"])
    again = _record(pair["twin"])
    assert again["twin"] == pair["native"].name, "the redo paired the copy with another drive"
    assert again["natives"] is None
    assert all(row["validity_known"] for row in _rows(pair["twin"]).values())
