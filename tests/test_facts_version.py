"""v0.3.32: a stored answer is keyed on a **rule version**, and no page computes what the sweep will.

The rig's finding (the v0.3.31 rig check of 2026-12-07, step 2) is one sentence: *"every update throws
away every stored answer, and History waits for all of it."* `.cache\\facts` held a record for every
lap of every drive, each carrying `code` = the size and `st_mtime_ns` of every file in `RULE_FILES`,
so **installing** v0.3.31 replaced those files and every record of every drive went stale at once:
the first History waited **114.69 s** and the warm-up then rewrote **952** facts files in **34 min** at
**1,654 s of CPU**, redoing answers that had not changed.

What this file pins, in the rig's order:

1. **the key is a version, not a date** — a stored record's `code` is an integer, the app folder's file
   dates appear nowhere in it, and moving a rule file's mtime expires nothing;
2. **a forgotten bump cannot pass** — a checked-in fixture of answers (facts, a drive record, the
   reader's rows, a sector grid) is compared with a fresh computation from the same synthetic drive;
   a difference with the same version fails, naming the value and the version, and the fixture writer
   **refuses to write** unless the version was bumped — so the bump is the deliberate act and the
   regeneration is the review of what changed;
3. **an old record is still readable** — another version's record is served to a page (`allow_stale`),
   marked, instead of the page waiting for the rebuild;
4. **a page does not compute what the sweep will** — with a live sweep claim, History and Report answer
   from what is stored, mark the drive, write nothing; with no sweep they compute, as v0.3.31 did (a
   test, an export, `SIMCOACH_WARM=0`);
5. **History says how far the redo is** — *"updating 12 of 96 drives"*;
6. **hover prefetch** — every drive link and every inactive tab carries `data-prefetch`, and the page
   carries the one script that binds them.

The drive is built by `ingest.synthetic.write_session` (deterministic in its seed), so the file runs
on the rig without its 2 GB of recordings.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from analysis import report as report_mod
from analysis import theory
from core import serve, serve_tabs, verdicts, warm
from core import session as session_mod
from ingest.synthetic import SyntheticTrack, write_session
from laps import factstore
from laps import facts as lap_facts

HERE = Path(__file__).resolve().parent
FIXTURE = HERE / "fixtures" / "rule_answers.json"

#: The fixture's own words for how it is regenerated — printed by every failure, so the next person
#: does not have to find this file to know what to do.
HOW = ("\n\nTo accept the change: bump the version of the store it belongs to "
       "(laps.facts.RULES_VERSION / laps.facts.DRIVE_RULES / analysis.theory.RULES / "
       "core.verdicts.RULES), then run\n    python tests/test_facts_version.py --write\n"
       "and read the fixture's diff: the values that moved are what the bump is claiming.")


@pytest.fixture(autouse=True)
def store(tmp_path):
    """Every store in this test's own folder — never the app folder's `.cache` (the isolation rule)."""
    previous = serve.SESSIONS_DIR
    theory.set_store_directory(tmp_path / "theory")      # also points `laps.facts` at tmp_path
    verdicts.set_directory(tmp_path / "verdicts")
    lame = warm.claim_directory()
    warm.set_claim_directory(tmp_path / "warm")
    serve._REPORT_CACHE.clear()
    try:
        yield tmp_path
    finally:
        theory.set_store_directory(None)
        verdicts.set_directory(None)
        warm.set_claim_directory(lame)
        serve.SESSIONS_DIR = previous
        serve._REPORT_CACHE.clear()


def _drive(base: Path, *, laps: int = 3, seed: int = 7) -> Path:
    """A finished synthetic drive, small enough to build inside a test, with a corner and a chicane."""
    track = SyntheticTrack("Test Ring", "GP", 1_400.0, seed, corners=8, corner_radius_m=25.0)
    return write_session(base, track, laps=laps, hz=20.0)


def _versions() -> dict[str, int]:
    """What every store in this file's answers says it was made by."""
    return {"facts": int(lap_facts.RULES_VERSION), "drive": int(lap_facts.DRIVE_RULES),
            "grid": int(theory.RULES), "verdicts": int(verdicts.RULES)}


def _forget(folder: Path) -> None:
    """Remove every stored answer of one drive — the state of a drive whose answers do not exist."""
    lap_facts.forget_drive(folder)
    verdicts.forget_one(folder)
    try:
        verdicts._record_path(Path(folder)).unlink()
    except OSError:
        pass
    store = lap_facts.facts_path(Path(folder) / "laps" / "lap_000.csv", folder).parent
    for path in store.glob("*.json") if store.is_dir() else []:
        path.unlink()


def _answers(folder: Path) -> dict:
    """The answers the fixture holds: one lap's facts, a drive's record, the reader's rows, a grid.

    Rounded where a float is compared (a microsecond, a millimetre), and **named** in the failure, so
    a difference says which value moved instead of "the dicts differ".
    """
    folder = Path(folder)
    facts = []
    for number, path in sorted(lap_facts.laps_of(folder).items()):
        entry = lap_facts.read(path, lap=number)
        assert entry is not None, f"lap {number} has no facts record"
        facts.append({
            "lap": number,
            "span": [round(entry.start_m, 3), round(entry.end_m, 3)],
            "marks": len(entry.marks),
            "first_mark": [round(value, 4) if value is not None else None
                           for value in entry.marks[0][:2]],
            "last_mark": [round(value, 4) if value is not None else None
                          for value in entry.marks[-1][:2]],
            "excursions": None if entry.excursions is None else
                          [[round(start, 3), round(end, 3)] for start, end in entry.excursions],
            "line": [len(entry.line),
                     [round(value, 2) for value in entry.line[0]] if entry.line else None,
                     [round(value, 2) for value in entry.line[-1]] if entry.line else None],
        })
    report = report_mod.build_report(folder)
    record = {
        "best_lap": report.get("best_lap"),
        "laps": [[row.get("number"), row.get("type"), bool(row.get("valid")),
                  None if row.get("time_s") is None else round(float(row["time_s"]), 6)]
                 for row in report.get("laps") or []],
        "corners": len(report.get("corners") or []),
        "per_lap": [[row.get("number"), len(row.get("corners") or [])]
                    for row in report.get("per_lap") or []],
    }
    answer = session_mod.summary(folder)
    reader = {
        "best_lap_s": None if answer.get("best_lap_s") is None
                      else round(float(answer["best_lap_s"]), 6),
        "lap_source": answer.get("lap_source"),
        "rows": [[row.get("number"), row.get("type"), bool(row.get("valid")),
                  None if row.get("time_s") is None else round(float(row["time_s"]), 6),
                  row.get("why_not")] for row in answer.get("lap_details") or []],
    }
    grid = theory._grid_of(folder)
    grid_answer = None if grid is None else {
        "sector_m": grid.sector_m, "sectors": grid.sectors, "length_m": round(grid.length_m, 3),
        "times": {str(lap): [None if value is None else round(float(value), 3) for value in row]
                  for lap, row in sorted(grid.times.items())},
    }
    return {"facts": facts, "drive": record, "reader": reader, "grid": grid_answer}


def _diff(fresh: dict, stored: dict, path: str = "") -> str | None:
    """The first value that moved, named with its dotted path — the sentence a failure prints."""
    if isinstance(fresh, dict) and isinstance(stored, dict):
        for key in fresh:
            if key not in stored:
                return f"{path}.{key}: the fixture has no such value"
            found = _diff(fresh[key], stored[key], f"{path}.{key}")
            if found:
                return found
        for key in stored:
            if key not in fresh:
                return f"{path}.{key}: the fresh answer has no such value"
        return None
    if isinstance(fresh, list) and isinstance(stored, list):
        if len(fresh) != len(stored):
            return f"{path}: {len(stored)} value(s) in the fixture, {len(fresh)} now"
        for index, (left, right) in enumerate(zip(fresh, stored)):
            found = _diff(left, right, f"{path}[{index}]")
            if found:
                return found
        return None
    if fresh != stored:
        return f"{path}: {stored!r} in the fixture, {fresh!r} now"
    return None


# ------------------------------------------------------------------------------------------ 1. the key
def test_a_stored_answer_is_keyed_on_a_version_and_carries_no_file_date(tmp_path):
    """The record's `code` is an integer, and none of the rule files' dates is anywhere in it.

    Read out of the **container** (v0.3.32: one `facts.scb` a drive), not out of one JSON a lap:
    the stamp is the text `[<shape version>, <code>]` that both stores spell through
    `laps.factstore.stamp_text`, so the rule is the same one and only its home moved.
    """
    folder = _drive(tmp_path / "pool", laps=1)
    path = next(iter(lap_facts.laps_of(folder).values()))
    assert lap_facts.write(path) is not None
    lap_facts.write_drive(folder, report_mod.build_report(folder))
    got = factstore.load(lap_facts.container_path(path), kind=factstore.FACTS,
                         lap=lap_facts._number_of(path), key=lap_facts.fingerprint(path))
    assert got is not None, "the lap's answer is not in the drive's container"
    stamp, _record = got
    version, code = json.loads(stamp)
    assert version == lap_facts.FACTS_VERSION, stamp
    assert isinstance(code, int), (
        f"a facts record's code is {code!r}: it must be a rule version, not a fingerprint "
        "of the rule files' dates (that is what staled 952 records on every install)"
        + HOW)
    assert code == lap_facts.RULES_VERSION
    drive = json.loads(lap_facts.drive_path(folder).read_text(encoding="utf-8"))
    assert drive["code"] == lap_facts.DRIVE_RULES, drive["code"]
    root = Path(lap_facts.__file__).resolve().parent.parent
    for name in lap_facts.RULE_FILES:
        stat = (root / name).stat()
        for value in (stat.st_size, stat.st_mtime_ns):
            assert str(value) not in stamp, (
                f"{name}'s {value} is in the record's stamp: the key still carries a file date" + HOW)


def test_moving_a_rule_files_date_expires_nothing(monkeypatch):
    """An install rewrites the rule files with the same bytes and a new mtime; no answer expires."""
    root = Path(lap_facts.__file__).resolve().parent.parent
    names = list(dict.fromkeys(list(lap_facts.RULE_FILES) + list(lap_facts.DRIVE_RULE_FILES)
                               + list(theory.RULE_FILES) + list(verdicts.RULE_FILES)))
    before = (lap_facts._fingerprint(), lap_facts._drive_fingerprint(), theory._fingerprint(),
              verdicts.fingerprint())
    stamps = {}
    try:
        for name in names:
            path = root / name
            stamp = path.stat().st_mtime_ns
            stamps[name] = stamp
            os.utime(path, ns=(stamp, stamp + 5_000_000_000))     # the install's new mtime
        after = (lap_facts._fingerprint(), lap_facts._drive_fingerprint(), theory._fingerprint(),
                 verdicts.fingerprint())
    finally:
        for name, stamp in stamps.items():
            os.utime(root / name, ns=(stamp, stamp))
    assert after == before, "a file's date still decides a stored answer"


def test_a_record_of_another_version_is_readable_when_a_page_asks_for_it(tmp_path, monkeypatch):
    """Item 1b: the page shows the stored answer and marks it; the sweep replaces it.

    Written the way the next build would write it — the same store, one rule version further on —
    because that is the state after a rule change and before the sweep has reached this drive.
    """
    folder = _drive(tmp_path / "pool", laps=1)
    path = next(iter(lap_facts.laps_of(folder).values()))
    stored = lap_facts.write(path)
    assert stored is not None
    monkeypatch.setattr(lap_facts, "_stamp", lambda: factstore.stamp_text(
        lap_facts.FACTS_VERSION, int(lap_facts.RULES_VERSION) + 1))
    assert lap_facts.write(path) is not None, "another version's answer was not written"
    monkeypatch.undo()
    assert lap_facts.read(path) is None, "a record of another version answered as this build's"
    stale = lap_facts.read(path, allow_stale=True)
    assert stale is not None and stale.stale, "the stored answer was not served to the page"
    assert stale.span == stored.span


def test_a_drive_record_of_another_version_is_served_and_says_it_is_not_current(tmp_path):
    folder = _drive(tmp_path / "pool", laps=1)
    report = report_mod.build_report(folder)
    lap_facts.write_drive(folder, report)
    record = json.loads(lap_facts.drive_path(folder).read_text(encoding="utf-8"))
    record["code"] = int(lap_facts.DRIVE_RULES) + 1
    lap_facts.drive_path(folder).write_text(json.dumps(record), encoding="utf-8")
    assert lap_facts.read_drive(folder) is None
    state = lap_facts.drive_state(folder, allow_stale=True)
    assert state["stored"] and not state["fresh"] and state["report"] is not None
    assert state["report"].get("track") == report.get("track")


# ------------------------------------------------------------------- 2. the fixture, and the forgotten bump
def test_a_rule_change_without_a_version_bump_cannot_pass(tmp_path):
    """The guard the rig asked for: answers checked in; a difference with the same version fails."""
    folder = _drive(tmp_path / "pool")
    fresh = _answers(folder)
    assert FIXTURE.is_file(), (
        f"the answers fixture {FIXTURE} is missing: a stored answer has no guard" + HOW)
    payload = json.loads(FIXTURE.read_text(encoding="utf-8"))
    versions = _versions()
    if payload.get("versions") != versions:
        pytest.fail("a rule version moved without the checked-in answers being reviewed: "
                    f"the fixture says {payload.get('versions')!r}, this build says {versions!r}. "
                    "A bump is only honest when the answers are looked at." + HOW)
    moved = ""
    for kind in ("facts", "drive", "reader", "grid"):
        found = _diff(fresh[kind], payload["answers"].get(kind))
        if found:
            moved = f"the {kind} answer moved with the same version: {found}"
            break
    assert not moved, moved + HOW


def _write_fixture() -> int:
    """`python tests/test_facts_version.py --write`: only after a **bump**, never to silence it."""
    import tempfile

    versions = _versions()
    old = {}
    if FIXTURE.is_file():
        old = json.loads(FIXTURE.read_text(encoding="utf-8")).get("versions") or {}
    if old == versions:
        print("refusing to write: no version moved ("
              + ", ".join(f"{name}={value}" for name, value in versions.items())
              + "). Bump the version of the store whose answer changed first.")
        return 1
    with tempfile.TemporaryDirectory() as scratch:
        base = Path(scratch)
        theory.set_store_directory(base / "theory")
        verdicts.set_directory(base / "verdicts")
        warm.set_claim_directory(base / "warm")
        try:
            answers = _answers(_drive(base / "pool"))
        finally:
            theory.set_store_directory(None)
            verdicts.set_directory(None)
    FIXTURE.parent.mkdir(parents=True, exist_ok=True)
    FIXTURE.write_text(json.dumps({"versions": versions, "answers": answers},
                                  indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print(f"wrote {FIXTURE} for {versions}")
    return 0


# ------------------------------------------------------------- 3. a page does not compute what is coming
def _frames(monkeypatch) -> dict:
    """Count the work a page must not do: a drive built, a folder classified, a lap measured."""
    counted = {"report": 0, "classify": 0, "measure": 0}
    real_report = report_mod.build_report
    real_classify = session_mod._compute_reader_answer
    real_measure = lap_facts.measure

    def report(*args, **kwargs):
        counted["report"] += 1
        return real_report(*args, **kwargs)

    def classify(*args, **kwargs):
        counted["classify"] += 1
        return real_classify(*args, **kwargs)

    def measure(*args, **kwargs):
        counted["measure"] += 1
        return real_measure(*args, **kwargs)

    monkeypatch.setattr(report_mod, "build_report", report)
    monkeypatch.setattr(session_mod, "_compute_reader_answer", classify)
    monkeypatch.setattr(lap_facts, "measure", measure)
    return counted


def test_with_a_live_sweep_history_and_the_report_serve_stored_answers_and_build_nothing(
        tmp_path, monkeypatch):
    """The rig's 114.69 s History and 36.27 s Report: with the sweep live, a page builds neither."""
    pool = tmp_path / "pool"
    folder = _drive(pool, laps=2)
    _drive(pool, laps=1, seed=9)                     # a sibling drive of the same car and track
    serve.SESSIONS_DIR = pool
    #: the state the rig was in: this drive has no answers of this build's, and the sweep is live
    _forget(folder)
    claim = warm.take_claim(pool)
    assert claim is not None, "the test could not take the sweep's claim"
    try:
        counted = _frames(monkeypatch)
        before = sorted(path.name for path in (tmp_path / "theory").rglob("*") if path.is_file())
        page = serve.history()
        report = serve.session_page(folder.name, tab="report")
        after = sorted(path.name for path in (tmp_path / "theory").rglob("*") if path.is_file())
    finally:
        claim.release()
    assert counted["classify"] == 0, "History computed a folder's reader answer on its own path"
    assert counted["report"] == 0, "the Report built the drive's record on its own path"
    assert counted["measure"] == 0, "a page measured a lap's facts"
    assert "updating" in page, "History did not mark the drive it is waiting for"
    assert "being prepared" in report or "updating" in report, (
        "the Report did not say its numbers are the stored ones")
    assert before == after, "a page wrote a stored answer the sweep was going to make"


def test_with_no_sweep_a_page_still_answers_as_v0331_did(tmp_path):
    """A test, an export, `SIMCOACH_WARM=0`: nothing will fill the gap, so the page works it out."""
    pool = tmp_path / "pool"
    folder = _drive(pool, laps=2)
    serve.SESSIONS_DIR = pool
    _forget(folder)
    page = serve.session_page(folder.name, tab="report")
    assert "<h2>" in page and len(page) > 5_000
    assert "being prepared" not in page, "the page claimed a sweep that is not running"
    assert lap_facts.read_drive(folder) is not None, "the page did not keep what it built"


# ---------------------------------------------------------------------------------- 4. how far the redo is
def test_history_says_how_far_the_redo_is(tmp_path):
    """Item 1c's words: *"updating 12 of 96 drives"* — read across processes, printed only when true."""
    pool = tmp_path / "pool"
    folder = _drive(pool, laps=1)
    serve.SESSIONS_DIR = pool
    claim = warm.take_claim(pool)
    assert claim is not None
    try:
        warm.remember_redo({"of": 96, "done": 12}, pool=pool)
        state = warm.redo_state(pool)
        assert state["live"] and state["of"] == 96 and state["done"] == 12
        line = serve._redo_line(0)
        assert "updating 12 of 96 drives" in line, line
        warm.remember_redo({"of": 96, "done": 96}, pool=pool, finished=True)
        assert serve._redo_line(0) == "", "a finished redo still printed a progress line"
    finally:
        claim.release()
    assert "earlier version" in serve._redo_line(3), (
        "with no sweep the page must say the answers are old, not that it is updating them")


# -------------------------------------------------------------------------------------- 5. prefetch
def test_every_drive_link_and_every_other_tab_can_be_prepared_before_the_click(tmp_path):
    """§3 E: resting the mouse prepares the page; the active tab is not a target."""
    pool = tmp_path / "pool"
    folder = _drive(pool, laps=1)
    serve.SESSIONS_DIR = pool
    report_mod.page_report(folder)
    page = serve.session_page(folder.name, tab="report")
    assert 'data-prefetch="tab"' in page, "no tab is prepared"
    import re

    links = re.findall(r"<a class='tab[^']*'[^>]*>", page)
    assert links, "no tab links on the page"
    on = [link for link in links if "tab on" in link]
    assert len(on) == 1, "one tab is on screen"
    assert "data-prefetch" not in on[0], "the tab on screen is a prefetch target"
    assert all("data-prefetch=" in link for link in links if link is not on[0])
    assert "pointerenter" in page and "SETTLE" in page, "the prefetch script is not on the page"
    history = serve.history()
    assert f'<a href="/session/{folder.name}" data-prefetch="drive"' in history, (
        "the Report is not prepared from History's drive link")
    assert "pointerenter" in history, "the prefetch script is not on History"


if __name__ == "__main__":
    import sys

    raise SystemExit(_write_fixture() if "--write" in sys.argv else 2)
