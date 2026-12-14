"""Local fix L18 (rig, 2026-12-01) — a part-lap the game calls valid is never the drive's best.

The driver's 15:47 Nordschleife drive: on lap 4 the driver crashed on the grass at 22.5 km of 25.4 km and
AMS2 sent the car to the pits. The rows cover 2 m to 22,664 m — 89 % of the lap — but AMS2 kept
`lap_valid = 1`, so `session.json` says `timed, valid`. The reader was right (it typed the lap `in`,
"the rows cover 89 % of the lap, not a whole lap") and the Report gave it no ★; History was not: no
other lap of that drive was usable, so `core/session.py` fell back to `session.json`'s claim and
printed "best 7:17.578" plus a "new best" badge, while the driver's real best (19:55, 7:21.171) had
none.

The fix: the fallback skips a lap the reader has *measured* as not whole (`whole is False`) or
impossible (`possible is False`). A lap it could not measure at all — no rows on disk — keeps the old
rule, which is why the third test below exists.

And the second half of the same rig report: the stored answers' fingerprint named only
`laps/read.py` and `laps/classify.py`, so the rule fixed in `core/session.py` kept serving the old
answer from `core/verdicts` until each folder changed on disk. Every file that decides the answer is
in the fingerprint now.
"""

from __future__ import annotations

import csv
import gzip
import json
from pathlib import Path

import pytest

from core import session as sessions
from core import verdicts
from ingest.synthetic import SyntheticTrack, write_session

RING = SyntheticTrack("Test Ring", "GP", 4_300.0, 1, corners=8, corner_radius_m=20.0)
CUT = 0.89          # the rig's lap covered 89 % of the track


def _meta(folder: Path) -> dict:
    return json.loads((folder / "session.json").read_text(encoding="utf-8"))


def _write_lap_csv(path: Path, rows: list[dict]) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def _cut_short(folder: Path, fraction: float = CUT) -> float:
    """Truncate the only lap of `folder` to `fraction` of the track, and make `session.json` claim it.

    The game's own behaviour on the rig: the rows stop at the pit entry and the lap is still written
    `timed, valid` with the time it took to get there.
    """
    length = float(_meta(folder)["track_length_m"])
    limit = fraction * length
    lap_path = folder / "laps" / "lap_001.csv"
    with lap_path.open(encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    kept = [row for row in rows if float(row["lap_dist_m"]) <= limit]
    assert len(kept) < len(rows), "the fixture did not cut anything"
    _write_lap_csv(lap_path, kept)

    with gzip.open(folder / "raw.csv.gz", "rt", encoding="utf-8") as handle:
        raw = list(csv.DictReader(handle))
    kept_raw = [row for row in raw if float(row["lap_dist_m"]) <= limit]
    with gzip.open(folder / "raw.csv.gz", "wt", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(raw[0]))
        writer.writeheader()
        writer.writerows(kept_raw)

    claimed = round(float(kept[-1]["t_s"]), 3)
    meta = _meta(folder)
    meta["laps"][0].update({"type": "timed", "valid": True, "time_s": claimed})
    (folder / "session.json").write_text(json.dumps(meta), encoding="utf-8")
    return claimed


@pytest.fixture()
def part_lap(tmp_path) -> tuple[Path, float]:
    """One drive whose only lap is the part-lap: exactly the shape the rig reported."""
    base = tmp_path / "sessions"
    base.mkdir()
    folder = write_session(base, RING, laps=1, hz=20.0)
    return folder, _cut_short(folder)


def test_the_reader_still_says_the_lap_is_not_whole(part_lap) -> None:
    """The measurement the fix turns on: 89 % of the track, `whole is False`, not usable."""
    folder, claimed = part_lap
    answer = sessions.summary(folder)
    row = answer["lap_details"][0]
    assert row["whole"] is False and row["usable"] is False
    assert row["coverage"] == pytest.approx(CUT, abs=0.01)
    assert row["type"] == "in", "the reader should type a lap that ends in the pits `in`"
    # ...and the game's own claim is what it is: a whole-looking timed lap
    assert _meta(folder)["laps"][0]["valid"] is True
    assert _meta(folder)["laps"][0]["time_s"] == claimed


def test_a_part_lap_the_game_calls_valid_is_not_the_drives_best(part_lap) -> None:
    """L18: with no lap it can show, History has no best for this drive — it does not fall back to it."""
    folder, claimed = part_lap
    answer = sessions.summary(folder)
    assert answer["best_lap_s"] is None, (
        f"History took the part-lap's {claimed} s as the drive's best")
    assert answer["best_lap"] is None
    assert answer["best_by_condition"] == {}


def test_history_prints_no_best_and_no_new_best_badge_for_it(part_lap, tmp_path, monkeypatch) -> None:
    """The page the driver saw: "best —", and the "new best" badge stays on the real best.

    An earlier, slower drive is present so that a part-lap taken as a best *would* beat it and earn
    the badge — the second half of the rig's report.
    """
    from fastapi.testclient import TestClient

    from core import serve

    folder, claimed = part_lap
    base = folder.parent
    earlier = write_session(base, RING, laps=2, hz=20.0)
    meta = _meta(earlier)
    for index, lap in enumerate(meta["laps"], start=1):
        lap.update({"number": index, "type": "timed", "valid": True,
                    "time_s": round(100.0 + index, 3)})
    meta["source"] = "native"
    (earlier / "session.json").write_text(json.dumps(meta), encoding="utf-8")
    # the comparison is "strictly earlier, by folder name": give both an explicit name so the slower
    # drive is earlier whatever order the fixture wrote them in
    stem = "2026-01-01_0000_ams2_test-ring_f-hit-g1"
    earlier = earlier.rename(base / f"{stem}-early")
    folder = folder.rename(base / f"{stem}-late")

    monkeypatch.setattr(serve, "SESSIONS_DIR", base)
    monkeypatch.setattr(serve, "_service", None)
    serve._REPORT_CACHE.clear()
    try:
        page = TestClient(serve.app).get("/history").text
    finally:
        serve._REPORT_CACHE.clear()
    section = page.split(f'data-session="{folder.name}"', 1)[1].split("</section>", 1)[0]
    assert "best —" in section, "History still prints a best for a drive with no whole lap"
    assert "newbest" not in section, "the part-lap drive wears the new-best badge"
    assert f'data-newbest' not in section
    # the real drive (whole laps) keeps its own best and is not disturbed by the rule
    other = page.split(f'data-session="{earlier.name}"', 1)[1].split("</section>", 1)[0]
    assert "best 1:41.000" in other, "the whole-lap drive lost its own best"


def test_a_folder_with_no_rows_keeps_the_old_fallback(tmp_path) -> None:
    """The rule is about laps the reader *measured*. One it could not measure keeps the old answer."""
    base = tmp_path / "sessions"
    base.mkdir()
    folder = write_session(base, RING, laps=1, hz=20.0)
    claimed = _meta(folder)["laps"][0]["time_s"]
    for path in [folder / "raw.csv.gz", *sorted((folder / "laps").glob("*.csv"))]:
        path.unlink()                       # nothing left to measure: the recorded claim stands
    answer = sessions.summary(folder)
    assert answer["best_lap_s"] == pytest.approx(claimed, abs=0.001)
    assert answer["best_source"] == "session.json"


# --------------------------------------------------------------------- the stored answers' identity
def test_the_fingerprint_names_every_file_that_decides_a_stored_answer() -> None:
    """L18's add-on: a rule fixed outside `laps/` used to keep old answers alive in the store.

    v0.3.32: the store's key is now a **rule version**, `verdicts.RULES` — an integer changed by
    hand when the reader's answer changes — and `RULE_FILES` still names every file whose content
    decides that answer, because that list is what an older record's fingerprint is recognised by
    (`verdicts._legacy_fingerprint`) and what the checked-in answers of
    `tests/test_facts_version.py` measure. The four names are pinned here: a reader rule added in a
    fifth file must be added to that list, or the record it decided can never be adopted or reviewed.
    """
    assert isinstance(verdicts.fingerprint(), int), (
        "the verdict store is keyed on a version, not on a fingerprint of file dates")
    assert verdicts.fingerprint() == verdicts.RULES
    assert set(verdicts.RULE_FILES) == {"laps/read.py", "laps/classify.py", "laps/authority.py",
                                        "core/session.py"}
    legacy = [verdicts.VERSION, [[name, 1, "0" * 32] for name in verdicts.RULE_FILES]]
    assert verdicts._code_matches(legacy), "a v0.3.31 record would be thrown away by this install"
    legacy[1][0][0] = "another/module.py"
    assert not verdicts._code_matches(legacy), "a record naming other rules was adopted"


def test_an_install_that_ships_the_same_bytes_does_not_expire_every_answer(tmp_path, monkeypatch) -> None:
    """A copied file is the same rule: its mtime is when it was copied (rig 2026-12-05, and 12-08).

    The rig's first page after an install was 159.8 s, and 55.2 s of it was the pool pass: an install
    rewrites the rule files with identical content and a new mtime, and the old size+mtime fingerprint
    expired all 62 stored answers. v0.3.26 replaced that with the content digest; v0.3.32 replaced
    the digest with a **version** (`verdicts.RULES`), because a comment must not expire an answer
    either. So: an install's new mtime changes nothing, and only a bump does.
    """
    before = verdicts.fingerprint()
    source = Path(__file__).resolve().parents[1] / "core" / "session.py"
    monkeypatch.setattr(verdicts, "RULES", int(before) + 1)
    assert verdicts.fingerprint() != before, "a bumped version did not reach the key"
    monkeypatch.undo()
    assert verdicts.fingerprint() == before
    assert source.read_bytes(), "the rule file is there"


def test_a_changed_rule_expires_a_stored_answer(tmp_path, monkeypatch) -> None:
    """A record written under one fingerprint is not served under another — the store asks again."""
    folder = write_session(tmp_path / "sessions", RING, laps=1, hz=20.0)
    store = tmp_path / "verdicts"
    verdicts.set_directory(store)
    try:
        answer = {"best_lap_s": 90.0, "best_lap": None, "best_by_condition": {},
                  "best_source": "reader", "lap_details": [], "lap_source": "reader"}
        verdicts.put(folder, sessions._folder_key(folder), answer)
        assert verdicts.get(folder, sessions._folder_key(folder)) is not None
        before = verdicts.fingerprint()
        monkeypatch.setattr(verdicts, "RULES", int(before) + 1)
        verdicts.forget()               # a restart: the in-memory answers do not carry over either
        assert verdicts.get(folder, sessions._folder_key(folder)) is None, \
            "a different fingerprint was served the old record"
    finally:
        verdicts.set_directory(None)
