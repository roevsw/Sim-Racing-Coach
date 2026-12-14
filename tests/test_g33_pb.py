"""G33 — the all-time best (PB) lap: which lap may be one, and which lap a drive is compared with.

The driver compares laps inside one drive; the fastest lap for a car on a track is often in an
earlier drive. `laps.pb` answers that, and this module pins the four rules that make the answer
trustworthy:

* only a **whole, valid, timed** lap can be a PB — the L18 lesson (a part-lap the game called valid is
  never one), and an invalid or pit lap is never one either;
* only the same **car, track and layout** competes;
* **conditions**: same conditions by default, any conditions only when the caller asks, and the
  answer then says so;
* the **native and SimHub windows of one drive are one drive**, and the native folder is carried for
  the Lines tab (it alone has x/z).

Plus the two things the page relies on: deleting the drive hands the answer to the next best, and the
answer costs no page time after the first ask.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from core import session as sessions
from ingest.synthetic import SyntheticTrack, write_session
from laps import pb

RING = SyntheticTrack("Test Ring", "GP", 4_300.0, 2, corners=8, corner_radius_m=20.0)


def _retime(folder: Path, times: list[float], *, conditions: dict | None = None,
            date_utc: str | None = None, source: str | None = None) -> Path:
    """Give a synthetic folder the lap times, conditions, date and source this test wants."""
    meta = json.loads((folder / "session.json").read_text(encoding="utf-8"))
    laps = meta["laps"]
    assert len(times) == len(laps), (len(times), len(laps))
    for lap, time_s in zip(laps, times):
        lap.update({"type": "timed", "valid": True, "time_s": time_s})
        if conditions is not None:
            lap["conditions"] = dict(conditions)
    if date_utc:
        meta["date_utc"] = date_utc
    if source:
        meta["source"] = source
    (folder / "session.json").write_text(json.dumps(meta), encoding="utf-8")
    return folder


@pytest.fixture()
def drives(tmp_path):
    base = tmp_path / "sessions"
    base.mkdir()
    older = _retime(write_session(base, RING, laps=2, hz=20.0), [101.0, 102.0],
                    conditions={"label": "dry", "temp_band": "cold"},
                    date_utc="2026-12-01T10:00:00Z", source="native")
    newer = _retime(write_session(base, RING, laps=2, hz=20.0), [99.5, 100.0],
                    conditions={"label": "dry", "temp_band": "cold"},
                    date_utc="2026-12-01T12:00:00Z", source="native")
    return base, older, newer


def test_the_pb_is_the_other_drives_whole_valid_timed_lap(drives) -> None:
    base, older, newer = drives
    best = pb.personal_best(older, folders=sessions.list_session_folders(base))
    assert best is not None and best.time_s == 99.5
    assert best.folder == newer and best.lap == 1
    assert best.same_conditions is True


def test_a_lap_that_is_not_whole_valid_and_timed_is_never_the_pb(drives) -> None:
    base, older, newer = drives
    meta = json.loads((newer / "session.json").read_text(encoding="utf-8"))
    meta["laps"][0]["valid"] = False                    # the quickest lap is now invalid
    (newer / "session.json").write_text(json.dumps(meta), encoding="utf-8")
    pb.forget()
    best = pb.personal_best(older, folders=sessions.list_session_folders(base))
    assert best is not None and best.time_s == 100.0, "an invalid lap became the PB"


def test_conditions_are_kept_apart_unless_the_caller_asks(drives) -> None:
    base, older, newer = drives
    _retime(newer, [90.0, 91.0], conditions={"label": "wet", "temp_band": "cold"})
    pb.forget()
    folders = sessions.list_session_folders(base)
    same = pb.personal_best(older, folders=folders)
    assert same is not None and same.time_s == 101.0, "a wet lap became a dry drive's PB"
    assert same.same_conditions is True
    any_weather = pb.personal_best(older, conditions="any", folders=folders)
    assert any_weather is not None and any_weather.time_s == 90.0
    assert any_weather.same_conditions is False, "the answer did not say the conditions differ"


def test_the_two_windows_of_one_drive_are_one_drive(drives) -> None:
    """G35 (a): one physical lap is one PB, and the copy that holds it is the **native** one.

    The SimHub window stamps the same lap a couple of seconds later and a hair quicker (99.4 against
    99.5 here, as Monza's 105.956971 against 105.957419 on the rig). Counting both as candidates made
    the SimHub clock the all-time best, so the native drive's own ★ lap came out *behind* the record
    on its own recording — the rig's Sebring lap 8 at +0.613. The windows are one drive and the
    native copy is the one that competes; a SimHub-only drive still gives its own PB
    (`test_a_simhub_drive_with_unknown_conditions_is_not_cut_off_from_the_pb`).
    """
    base, older, newer = drives
    # the same afternoon, the same laps, recorded a second apart by the two windows
    twin = _retime(write_session(base, RING, laps=2, hz=20.0), [99.4, 100.2],
                   conditions={"label": "dry", "temp_band": "cold"},
                   date_utc="2026-12-01T12:00:02Z", source="simhub")
    pb.forget()
    best = pb.personal_best(older, folders=sessions.list_session_folders(base))
    assert best is not None and best.time_s == 99.5, \
        "the SimHub copy's own clock became the PB of a drive whose native copy is on disk"
    assert best.folder == newer and best.source == "native"
    assert best.lap == 1, "the PB is not the native copy's lap of the same number"
    assert best.native_folder == newer, "the native copy was not carried for the Lines tab"
    # and the twin is not a second candidate anywhere: one drive, one card
    cards = pb.personal_bests(sessions.list_session_folders(base))
    assert [(card.session_id, card.time_s) for card in cards] == [(newer.name, 99.5)], cards
    assert twin.is_dir(), "the SimHub copy is on disk and still did not compete"


def test_deleting_the_pb_drive_hands_the_answer_to_the_next_best(drives) -> None:
    base, older, newer = drives
    folders = sessions.list_session_folders(base)
    assert pb.personal_best(older, folders=folders).time_s == 99.5
    shutil.rmtree(newer)                 # the drive is gone, as a delete leaves it
    pb.forget()
    best = pb.personal_best(older, folders=sessions.list_session_folders(base))
    assert best is not None and best.folder == older and best.time_s == 101.0, \
        "the PB did not fall back to the drive that is still on disk"


def test_every_key_has_one_pb_and_the_gap_is_the_drivers_gap(drives) -> None:
    base, older, newer = drives
    bests = pb.personal_bests(sessions.list_session_folders(base))
    assert [(round(best.time_s, 3), best.lap) for best in bests] == [(99.5, 1)]
    assert pb.gap_to(bests[0], 100.25) == 0.75
    assert pb.gap_to(bests[0], 99.0) == -0.5
    assert pb.gap_to(bests[0], None) is None


def test_the_answer_is_cached_until_the_folders_change(drives) -> None:
    base, older, newer = drives
    folders = sessions.list_session_folders(base)
    first = pb.personal_best(older, folders=folders)
    corpus = pb._corpus(folders)
    assert pb._corpus(folders) is corpus, "the corpus was rebuilt for a second ask"
    _retime(newer, [98.0, 100.0])
    # a changed `session.json` is a changed folder identity: the corpus is rebuilt and the answer moves
    assert pb.personal_best(older, folders=folders).time_s == 98.0, \
        "a changed folder was served from the old corpus"
    again = pb._corpus(folders)
    assert pb._corpus(folders) is again, "the rebuilt corpus was not kept for the next ask"


# ------------------------------------------------------- `unknown` is a wildcard, not a weather (driver)
def test_a_simhub_drive_with_unknown_conditions_is_not_cut_off_from_the_pb(drives) -> None:
    """The 15:47 SimHub drive's laps say `unknown`; it must still see the native drive's PB."""
    base, older, newer = drives
    _retime(newer, [99.5, 100.0], conditions={"label": "unknown"})
    pb.forget()
    best = pb.personal_best(newer, folders=sessions.list_session_folders(base))
    assert best is not None and best.time_s == 99.5, "the SimHub drive was cut off from its own PB"
    assert best.conditions_note == "conditions unknown", best.conditions_note


def test_an_unknown_conditions_lap_is_never_excluded_from_a_known_drives_pool(drives) -> None:
    """And the other way round: a known-conditions drive may be given an unknown-conditions lap."""
    base, older, newer = drives
    _retime(newer, [90.0, 91.0], conditions={"label": "unknown"})
    pb.forget()
    best = pb.personal_best(older, folders=sessions.list_session_folders(base))
    assert best is not None and best.time_s == 90.0
    assert best.same_conditions is False
    assert best.conditions_note == "conditions unknown", best.conditions_note


def test_two_known_but_different_conditions_still_say_different(drives) -> None:
    base, older, newer = drives
    _retime(newer, [90.0, 91.0], conditions={"label": "wet", "temp_band": "cold"})
    pb.forget()
    best = pb.personal_best(older, conditions="any", folders=sessions.list_session_folders(base))
    assert best is not None and best.time_s == 90.0
    assert best.conditions_note == "different conditions", best.conditions_note


def test_the_history_card_is_one_row_per_track_and_car(drives) -> None:
    """Compact by the driver's decision: a dry and a wet best are one row, the quicker lap."""
    base, older, newer = drives
    _retime(newer, [90.0, 91.0], conditions={"label": "wet", "temp_band": "cold"})
    pb.forget()
    folders = sessions.list_session_folders(base)
    rows = pb.personal_bests(folders)
    assert len(rows) == 1, f"the card has {len(rows)} rows for one track and car"
    assert rows[0].time_s == 90.0 and rows[0].condition_key == "wet/cold"
    per_condition = pb.personal_bests(folders, per_condition=True)
    assert sorted(row.condition_key for row in per_condition) == ["dry/cold", "wet/cold"]
