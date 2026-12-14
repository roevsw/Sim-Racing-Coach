"""G33 items (i) and (j) — History's PB card, and each drive's gap to the PB as it stood then.

The driver asked History for two numbers, and this release builds them as data: **the driver decides
where on the page they go**, so `core/serve.py` and `core/serve_tabs.py` are untouched and nothing is
printed. `laps.history.pb_card` and `laps.history.pb_history` return it, and this file is their only
reader.

* **the card (i)** names the PB — the time, the date, `PB 1:58.866, 30 Nov 00:14` — with the car and
  track it was driven in, and the link that opens exactly that lap: `/session/<id>?lap=N&tab=report`.
  That route is the page's own (`core.serve.session_page` takes `lap` and `tab`); the test below
  opens the link on the app and gets the Report back printing "Where the time went — lap N vs lap R"
  for the card's N, so the card needs no new route and no new parameter;
* **the trend (j)** gives every drive's best lap the gap to the PB **as it stood then** — the best lap
  of every drive strictly earlier in the folder-name order, which is the rule History's own badge
  already uses (`core.serve.new_best_ids`). A drive with nothing earlier has no gap at all (`None`,
  never 0.0); a drive that beat what it faced shows a negative gap and `was_pb`; a lap driven later
  cannot rewrite what an earlier drive was measured against; and deleting the drive that held the PB
  moves both the card and the trend on.

Which lap may be a PB is **not re-decided here**: `laps.pb.qualifying` (whole, valid, timed,
possible — the L18 lesson), `identity`, `condition_key` and `_same_drive` are the foundation, and
every fixture below is built so that a wrong answer would be visible — a part-lap the game called
valid at 95.000 s that would have been a record, a wet lap that would have beaten a dry one, two
windows of one afternoon that would have counted twice, a second car, and a drive whose gap would be
0.0 if "nothing earlier" were confused with "the same time".
"""

from __future__ import annotations

import csv
import gzip
import json
import shutil
from pathlib import Path

import pytest
from real_drives import drive, needs, own

from core import session as sessions
from ingest.synthetic import SyntheticTrack, write_session
from laps import history, pb

REPO = Path(__file__).resolve().parents[1]

RING = SyntheticTrack("Test Ring", "GP", 4_300.0, 2, corners=8, corner_radius_m=20.0)
DRY = {"label": "dry", "temp_band": "cold"}
WET = {"label": "wet", "temp_band": "cold"}

#: The rig's real drives, found by name: `sessions/<name>` on the rig and `.scratch/` here.
IMOLA_NATIVE = drive("2026-11-30_0014_ams2_imolaams2_formula-hitech-gen1-model3-3")
IMOLA_SIMHUB = drive("2026-11-30_0014_ams2_imolaams2_formula-hitech-gen1-model3-2")
MONZA = drive("2026-11-29_2140_ams2_monza_formula-hitech-gen1-model3-low-d")
NURB_1134 = drive("2026-11-29_1134_ams2_nurburgring-2020_formula-hitech-gen1-model3")
NURB_1603 = drive("2026-11-29_1603_ams2_nurburgring-2020_formula-hitech-gen1-model3-2")

needs_imola_native = needs(IMOLA_NATIVE, "the 2026-11-30 00:14 Imola native drive")
needs_imola_simhub = needs(IMOLA_SIMHUB, "the 2026-11-30 00:14 Imola SimHub drive")


# --------------------------------------------------------------------------------------------------
# The fixtures
# --------------------------------------------------------------------------------------------------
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


def _session(base: Path, name: str, times: list[float], *, date_utc: str,
             conditions: dict | None = DRY, source: str = "native_ams2",
             car: str = "F-HIT G1") -> Path:
    """One synthetic drive, renamed `name` — the folder name is the session id and the trend's order."""
    folder = write_session(base, RING, laps=len(times), hz=20.0, car=car)
    _retime(folder, times, conditions=conditions, date_utc=date_utc, source=source)
    target = base / name
    assert not target.exists(), target
    folder.rename(target)
    return target


def _cut_short(folder: Path, *, claim_s: float | None = None, fraction: float = 0.89) -> float:
    """Truncate the only lap of `folder` to `fraction` of the track, and make `session.json` claim it.

    The rig's 15:47 Nordschleife lap (L18): the rows stop at the pit entry and AMS2 still writes the
    lap `timed, valid` with the time it took to get there. `claim_s` overrides the claim, so a test
    can make the part-lap quicker than every whole lap on the track — which is exactly the lap that
    must never become a PB or a new best.
    """
    length = float(json.loads((folder / "session.json").read_text(encoding="utf-8"))["track_length_m"])
    limit = fraction * length
    lap_path = folder / "laps" / "lap_001.csv"
    with lap_path.open(encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    kept = [row for row in rows if float(row["lap_dist_m"]) <= limit]
    assert len(kept) < len(rows), "the fixture did not cut anything"
    with lap_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(kept)
    with gzip.open(folder / "raw.csv.gz", "rt", encoding="utf-8") as handle:
        raw = list(csv.DictReader(handle))
    with gzip.open(folder / "raw.csv.gz", "wt", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(raw[0]))
        writer.writeheader()
        writer.writerows([row for row in raw if float(row["lap_dist_m"]) <= limit])

    meta = json.loads((folder / "session.json").read_text(encoding="utf-8"))
    claimed = claim_s if claim_s is not None else round(float(kept[-1]["t_s"]), 3)
    meta["laps"][0].update({"type": "timed", "valid": True, "time_s": claimed})
    (folder / "session.json").write_text(json.dumps(meta), encoding="utf-8")
    return claimed


def _best(folder: Path) -> float | None:
    """The quickest lap of `folder` that may be a PB, from the one authority (`core.session.summary`)."""
    times = [float(row["time_s"]) for row in pb.qualifying(sessions.summary(folder))]
    return min(times) if times else None


@pytest.fixture()
def base(tmp_path) -> Path:
    root = tmp_path / "sessions"
    root.mkdir()
    return root


@pytest.fixture()
def three_drives(base) -> tuple[Path, list[Path]]:
    """101, then 99.5, then 98: a trend that falls, each drive beating the one before it."""
    first = _session(base, "2026-12-01_0900_ams2_test-ring_gp", [101.0, 102.0],
                     date_utc="2026-12-01T09:00:00Z")
    second = _session(base, "2026-12-01_1000_ams2_test-ring_gp", [99.5, 100.0],
                      date_utc="2026-12-01T10:00:00Z")
    third = _session(base, "2026-12-01_1100_ams2_test-ring_gp", [98.0, 100.0],
                     date_utc="2026-12-01T11:00:00Z")
    pb.forget()
    return base, [first, second, third]


# --------------------------------------------------------------------------------------------------
# (i) the card
# --------------------------------------------------------------------------------------------------
def test_the_card_names_the_pb_and_links_to_its_own_lap(three_drives) -> None:
    """The card is the other drive's lap: its time, its date, its session id and its own lap number."""
    _base, (first, second, third) = three_drives
    card = history.pb_card(first, folders=[first, second, third])
    assert card is not None
    assert (card["session_id"], card["lap"], card["time_s"]) == (third.name, 1, 98.0)
    assert card["clock"] == "1:38.000" and card["clock"] in card["label"]
    assert card["label"].startswith("PB 1:38.000, 1 Dec")
    assert card["href"] == f"/session/{third.name}?lap=1&tab=report"
    assert (card["car"], card["track"], card["layout"]) == ("F-HIT G1", "Test Ring", "GP")
    assert card["condition_key"] == "dry/cold" and card["same_conditions"] is True


def test_the_cards_link_opens_that_lap_on_the_page(three_drives, monkeypatch) -> None:
    """`/session/<id>?lap=N&tab=report` is a page the app already has: it must come back, on lap N."""
    from fastapi.testclient import TestClient

    from core import serve

    base, (first, second, third) = three_drives
    card = history.pb_card(first, folders=[first, second, third])
    assert card["session_id"] == third.name
    monkeypatch.setattr(serve, "SESSIONS_DIR", base)
    client = TestClient(serve.app)
    page = client.get(card["href"])
    assert page.status_code == 200, page.text[:300]
    assert f"Where the time went — lap {card['lap']} vs lap " in page.text, \
        "the card's link did not open the PB lap"


def test_the_card_is_one_row_per_track_and_car_and_the_native_copy_is_its_source(base) -> None:
    """Driver, 2026-12-02: the card is compact — one row per track and car, the quicker lap.

    A dry and a wet best are **one** row (the quicker), and the row states the conditions it was
    driven in. The same dry drive recorded by both windows is one drive: the card names the lap the
    drive holds — the native copy's — and not the SimHub window's clock for it (G35 (a), rig
    2026-12-03: the twin's own time differs by milliseconds, so "the quicker window" is a coin toss
    and the native Report has to keep its own ★ lap).
    """
    dry = _session(base, "2026-12-01_0900_ams2_test-ring_gp", [101.0, 102.0],
                   date_utc="2026-12-01T09:00:00Z")
    wet = _session(base, "2026-12-01_1000_ams2_test-ring_gp", [90.0, 91.0],
                   date_utc="2026-12-01T10:00:00Z", conditions=WET)
    pb.forget()
    cards = history.pb_cards([dry, wet])
    assert [(card["condition_key"], card["time_s"]) for card in cards] == [("wet/cold", 90.0)], \
        "one track and car produced more than one card row"

    twin = _session(base, "2026-12-01_0901_ams2_test-ring_gp", [99.4, 102.0],
                    date_utc="2026-12-01T09:00:02Z", source="simhub")
    pb.forget()
    cards = history.pb_cards([dry, twin])
    assert len(cards) == 1, "the two windows of one drive became two cards"
    card = cards[0]
    assert card["session_id"] == dry.name and card["time_s"] == 101.0, \
        "the SimHub twin's clock became the card of a drive whose native copy is on disk"
    assert card["native_folder"] == str(dry), \
        "the card lost the native copy the Lines tab needs"
    per_drive = history.pb_card(dry, folders=[dry, twin])
    assert per_drive["session_id"] == dry.name and per_drive["native_folder"] == str(dry)


def test_a_pb_in_another_conditions_set_is_a_different_card_that_says_so(base) -> None:
    """`conditions="any"` is the driver's opt-in, and the card says the conditions differ."""
    dry = _session(base, "2026-12-01_0900_ams2_test-ring_gp", [101.0, 102.0],
                   date_utc="2026-12-01T09:00:00Z")
    wet = _session(base, "2026-12-01_1000_ams2_test-ring_gp", [90.0, 91.0],
                   date_utc="2026-12-01T10:00:00Z", conditions=WET)
    pb.forget()
    same = history.pb_card(dry, folders=[dry, wet])
    assert same["time_s"] == 101.0 and same["same_conditions"] is True
    any_weather = history.pb_card(dry, conditions="any", folders=[dry, wet])
    assert any_weather["time_s"] == 90.0 and any_weather["session_id"] == wet.name
    assert any_weather["same_conditions"] is False, "the card did not say the conditions differ"
    assert any_weather["condition_key"] == "wet/cold"


def test_the_cards_date_is_spelled_the_same_way_on_windows() -> None:
    """`%-d` is glibc-only and raises `ValueError` on Windows — the app's own machine (rig L18 era)."""
    assert pb._short_date("2026-12-01T11:00:00Z") == "1 Dec 11:00"
    assert pb._short_date("2026-12-15T07:05:00Z") == "15 Dec 07:05"
    assert pb._short_date(None) == "date unknown"
    assert pb._short_date("not a date") == "not a date"


def test_a_drive_with_nothing_qualifying_has_no_card(base) -> None:
    """L18: a folder whose only lap is a part-lap has no card — and no PB anywhere either."""
    part = _session(base, "2026-12-01_0900_ams2_test-ring_gp", [95.0], date_utc="2026-12-01T09:00:00Z")
    _cut_short(part, claim_s=95.0)
    pb.forget()
    assert sessions.summary(part)["lap_details"][0]["whole"] is False
    assert history.pb_card(part, folders=[part]) is None


# --------------------------------------------------------------------------------------------------
# (j) the trend
# --------------------------------------------------------------------------------------------------
def test_every_drive_carries_the_gap_to_the_pb_as_it_stood_then(three_drives) -> None:
    """The three rows: no gap, then -1.5, then -1.5 — each drive against the drives before it."""
    base, (first, second, third) = three_drives
    rows = history.pb_history(sessions.list_session_folders(base))
    assert [(row["session_id"], row["best_s"], row["pb_then_s"], row["gap_s"], row["was_pb"])
            for row in rows] == [
        (first.name, 101.0, None, None, False),
        (second.name, 99.5, 101.0, -1.5, True),
        (third.name, 98.0, 99.5, -1.5, True),
    ]
    assert rows[0]["pb_then"] is None and rows[1]["pb_then"]["session_id"] == first.name
    assert rows[1]["pb_then"]["href"] == f"/session/{first.name}?lap=1&tab=report"
    assert rows[0]["href"] == f"/session/{first.name}?lap=1&tab=report"
    assert rows[0]["drive_folders"] == [str(first)]


def test_a_drive_with_no_earlier_comparable_drive_has_no_gap_not_zero(three_drives) -> None:
    """`None` is "there was nothing to beat"; 0.0 is "the drive equalled the PB", and it is different."""
    base, (first, _second, _third) = three_drives
    tie = _session(base, "2026-12-01_1200_ams2_test-ring_gp", [101.0, 103.0],
                   date_utc="2026-12-01T12:00:00Z")
    pb.forget()
    rows = history.pb_history([first, tie])
    assert rows[0]["gap_s"] is None and rows[0]["pb_then_s"] is None and rows[0]["was_pb"] is False
    assert rows[1]["gap_s"] == 0.0, "an equal lap is a gap of zero, not no gap"
    assert rows[1]["was_pb"] is False, "an equal lap is not a new best"


def test_a_later_faster_lap_does_not_rewrite_history(three_drives) -> None:
    """The third drive's 98 s lap must not change what the second drive was measured against."""
    _base, (first, second, third) = three_drives
    alone = next(row for row in history.pb_history([first, second]) if row["session_id"] == second.name)
    assert (alone["pb_then_s"], alone["gap_s"], alone["was_pb"]) == (101.0, -1.5, True)
    everything = next(row for row in history.pb_history([first, second, third])
                      if row["session_id"] == second.name)
    assert everything == alone, "the later drive rewrote the earlier drive's history"


def test_conditions_and_cars_are_not_compared(base) -> None:
    """A wet 90 s lap is not the dry trend's record, and another car is not this car's rival."""
    dry_first = _session(base, "2026-12-01_0900_ams2_test-ring_gp", [101.0, 102.0],
                         date_utc="2026-12-01T09:00:00Z")
    wet = _session(base, "2026-12-01_1000_ams2_test-ring_gp", [90.0, 91.0],
                   date_utc="2026-12-01T10:00:00Z", conditions=WET)
    other_car = _session(base, "2026-12-01_1030_ams2_test-ring_gp", [80.0, 81.0],
                         date_utc="2026-12-01T10:30:00Z", car="GT3 Example")
    dry_second = _session(base, "2026-12-01_1100_ams2_test-ring_gp", [100.0, 101.0],
                          date_utc="2026-12-01T11:00:00Z")
    pb.forget()
    rows = history.pb_history([dry_first, wet, other_car, dry_second])
    assert [(row["session_id"], row["condition_key"], row["pb_then_s"], row["gap_s"], row["was_pb"])
            for row in rows] == [
        (dry_first.name, "dry/cold", None, None, False),
        (wet.name, "wet/cold", None, None, False),
        (other_car.name, "dry/cold", None, None, False),
        (dry_second.name, "dry/cold", 101.0, -1.0, True),
    ], "a wet lap or another car became the dry trend's record"


def test_a_part_lap_the_game_called_valid_is_never_in_the_trend(base) -> None:
    """L18: the drive whose only lap is cut short at 95.000 s has no row and is nobody's record."""
    first = _session(base, "2026-12-01_0900_ams2_test-ring_gp", [101.0, 102.0],
                     date_utc="2026-12-01T09:00:00Z")
    cut = _session(base, "2026-12-01_1000_ams2_test-ring_gp", [95.0], date_utc="2026-12-01T10:00:00Z")
    _cut_short(cut, claim_s=95.0)          # quicker than any whole lap here, and still no PB
    third = _session(base, "2026-12-01_1100_ams2_test-ring_gp", [100.0, 101.0],
                     date_utc="2026-12-01T11:00:00Z")
    pb.forget()
    rows = history.pb_history([first, cut, third])
    assert [row["session_id"] for row in rows] == [first.name, third.name], \
        "the part-lap became a drive's best lap in the trend"
    assert (rows[1]["pb_then_s"], rows[1]["gap_s"]) == (101.0, -1.0)
    assert history.pb_card(first, folders=[first, cut, third])["session_id"] == third.name


def test_the_two_windows_of_one_drive_are_one_row(base) -> None:
    """The native and SimHub copies of one afternoon are one drive, counted once, native carried.

    G35 (a): the one row is the **native** copy's lap — the SimHub window timed the same lap 0.1 s
    quicker here, and that clock may not be the drive's best when its native recording is on disk.
    Both folders are still named (History lists folders, and Lines needs the native one).
    """
    earlier = _session(base, "2026-12-01_0900_ams2_test-ring_gp", [101.0, 102.0],
                       date_utc="2026-12-01T09:00:00Z")
    native = _session(base, "2026-12-01_1000_ams2_test-ring_gp", [100.0, 101.0],
                      date_utc="2026-12-01T10:00:00Z", source="native_ams2")
    simhub = _session(base, "2026-12-01_1000_ams2_test-ring_gp-2", [99.9, 101.0],
                      date_utc="2026-12-01T10:00:02Z", source="simhub")
    pb.forget()
    rows = history.pb_history([earlier, native, simhub])
    assert [row["session_id"] for row in rows] == [earlier.name, native.name], \
        "one afternoon recorded by two windows became two drives, or the twin named the row"
    pair = rows[1]
    assert sorted(pair["drive_folders"]) == sorted([str(native), str(simhub)])
    assert pair["sessions"] == sorted([native.name, simhub.name])
    assert pair["native_folder"] == str(native), "the native copy was not carried for Lines"
    assert (pair["best_s"], pair["pb_then_s"], pair["gap_s"], pair["was_pb"]) == (100.0, 101.0, -1.0, True)


def test_deleting_the_pb_drive_moves_the_card_and_the_trend_on(three_drives) -> None:
    """Nothing is stored: the folders on disk are the answer, so a delete hands both on."""
    base, (first, second, third) = three_drives
    card = history.pb_card(first, folders=[first, second, third])
    assert card["session_id"] == third.name and card["time_s"] == 98.0
    shutil.rmtree(third)
    pb.forget()
    folders = sessions.list_session_folders(base)
    assert [folder.name for folder in folders] == [second.name, first.name]
    card = history.pb_card(first, folders=folders)
    assert card is not None and (card["session_id"], card["time_s"]) == (second.name, 99.5)
    assert card["href"] == f"/session/{second.name}?lap=1&tab=report"
    rows = history.pb_history(folders)
    assert [(row["session_id"], row["pb_then_s"], row["gap_s"], row["was_pb"]) for row in rows] == [
        (first.name, None, None, False),
        (second.name, 101.0, -1.5, True),
    ]


# --------------------------------------------------------------------------------------------------
# the cost (G15), and that no page has been given any of this
# --------------------------------------------------------------------------------------------------
def test_a_session_id_with_a_space_is_encoded_in_the_link() -> None:
    """The link is a path: an id that is not safe in one is percent-encoded, not cut in two."""
    assert history.session_link("2026-12-01 0900_test ring", 3) == \
        "/session/2026-12-01%200900_test%20ring?lap=3&tab=report"


def test_the_trend_agrees_with_historys_own_new_best_badge(three_drives) -> None:
    """`was_pb` is the badge's own rule (`core.serve.new_best_ids`), counted on the same drives."""
    from core import serve

    base, (first, second, third) = three_drives
    entries = [sessions.summary(folder) for folder in sessions.list_session_folders(base)]
    badge = serve.new_best_ids(entries)
    rows = history.pb_history(sessions.list_session_folders(base))
    assert {row["session_id"] for row in rows if row["was_pb"]} == set(badge) == {second.name, third.name}
    assert badge[second.name] == (rows[1]["condition_key"],)


def test_no_argument_means_the_apps_own_sessions_folder(base, monkeypatch) -> None:
    """The default corpus is what `laps.pb` reads for a page: `core.session.list_session_folders()`."""
    first = _session(base, "2026-12-01_0900_ams2_test-ring_gp", [101.0, 102.0],
                     date_utc="2026-12-01T09:00:00Z")
    second = _session(base, "2026-12-01_1000_ams2_test-ring_gp", [99.5, 100.0],
                      date_utc="2026-12-01T10:00:00Z")
    asked: list[int] = []

    def listing():
        asked.append(1)
        return sessions.list_session_folders(base)

    monkeypatch.setattr(pb, "list_session_folders", listing)
    pb.forget()
    rows = history.pb_history()
    assert asked, "the default corpus did not ask the app where its sessions are"
    assert [(row["session_id"], row["gap_s"]) for row in rows] == [(first.name, None),
                                                                   (second.name, -1.5)]
    assert history.pb_card(second)["session_id"] == second.name


def test_the_trend_reads_each_folder_once_and_the_corpus_is_kept(three_drives, monkeypatch) -> None:
    """One `core.session.summary` per folder for the first ask, none for the second."""
    base, (first, second, third) = three_drives
    folders = [first, second, third]
    asked: list[str] = []
    real = pb.summary

    def counting(folder):
        asked.append(str(folder))
        return real(folder)

    monkeypatch.setattr(pb, "summary", counting)
    pb.forget()
    first_rows = history.pb_history(folders)
    assert len(asked) == len(folders), f"{len(asked)} folder reads for {len(folders)} folders"
    assert history.pb_history(folders) == first_rows
    assert len(asked) == len(folders), "the second ask read a folder again"
    # a card is answered from the same corpus
    assert history.pb_card(first, folders=folders)["session_id"] == third.name
    assert len(asked) == len(folders), "a card asked the folders all over again"


def test_history_prints_the_card_and_the_gap_and_asking_again_changes_nothing(
        three_drives, monkeypatch) -> None:
    """The driver's placement (2026-12-02): the card and the gap are **on** History now.

    This test used to assert the opposite — that no page had been given them, because the placement
    was the driver's to approve. The driver approved it (one compact card per track and car, each drive's gap
    to the PB as it stood then), so it pins that History prints them and that asking a second time
    gives the identical page.
    """
    from fastapi.testclient import TestClient

    from core import serve

    base, (first, second, third) = three_drives
    monkeypatch.setattr(serve, "SESSIONS_DIR", base)
    client = TestClient(serve.app)
    page = client.get("/history").text
    assert "<h3>All-time bests</h3>" in page, "History has no PB card"
    assert "vs the PB then" in page, "History prints no gap to the PB as it stood then"
    assert page.count("<tr><td>") >= 1
    assert client.get("/history").text == page, "asking again changed the page"

def test_the_real_imola_pair_is_one_drive_and_its_card_opens_the_pb_lap() -> None:
    """One afternoon, two windows: the card names the native lap, and the trend has one row per key."""
    folders = [folder for folder in sessions.list_session_folders(IMOLA_NATIVE.parent)
               if folder.name in (IMOLA_NATIVE.name, IMOLA_SIMHUB.name)]
    assert len(folders) == 2, f"this copy of the rig has {len(folders)} Imola folders"
    pb.forget()
    card = history.pb_card(IMOLA_NATIVE, folders=folders)
    if card is None or _best(IMOLA_NATIVE) is None:
        pytest.skip("this copy of the Imola native drive has no qualifying lap")
    assert card["session_id"] == IMOLA_NATIVE.name and Path(card["folder"]).name == card["session_id"]
    assert card["time_s"] == _best(IMOLA_NATIVE), "the card is not the drive's own quickest whole lap"
    assert card["lap"] in [row["number"] for row in pb.qualifying(sessions.summary(IMOLA_NATIVE))]
    assert card["href"] == f"/session/{card['session_id']}?lap={card['lap']}&tab=report"
    assert card["native_folder"] == str(IMOLA_NATIVE), \
        "the app's own source id is native_ams2: the native copy must still be carried"
    rows = history.pb_history(folders)
    assert len({tuple(row["drive_folders"]) for row in rows}) == 1, \
        "the two windows of one Imola drive became two drives"
    assert all(row["gap_s"] is None and row["was_pb"] is False for row in rows), \
        "the only drive on the track has a gap"
    # SimHub records no weather, so the one drive has two condition keys — and therefore two cards,
    # which is the foundation's own rule (`condition_key`), not a card that lost a drive
    cards = history.pb_cards(folders)
    assert len(cards) == 1, "one track and car produced two card rows"
    assert cards[0]["session_id"] == IMOLA_NATIVE.name and cards[0]["time_s"] == card["time_s"]
    assert cards[0]["native_folder"] == str(IMOLA_NATIVE)


@needs_imola_native
@needs_imola_simhub
def test_a_simhub_pb_carries_the_native_copy_for_lines() -> None:
    """The SimHub copy is a PB in its own (unknown) conditions, and it must carry the native folder."""
    folders = [folder for folder in sessions.list_session_folders(IMOLA_NATIVE.parent)
               if folder.name in (IMOLA_NATIVE.name, IMOLA_SIMHUB.name)]
    pb.forget()
    card = history.pb_card(IMOLA_SIMHUB, folders=folders)
    if card is None:
        pytest.skip("this copy of the Imola SimHub drive has no qualifying lap")
    # the SimHub copy's conditions are `unknown`, which never excludes a lap: the quicker native lap
    # of the same drive may hold the card, and the card must still carry the native folder for Lines
    assert card["session_id"] in (IMOLA_SIMHUB.name, IMOLA_NATIVE.name)
    assert card["time_s"] == min(_best(IMOLA_SIMHUB) or 9e9, _best(IMOLA_NATIVE) or 9e9)
    assert card["native_folder"] == str(IMOLA_NATIVE), \
        "the SimHub card did not carry the native copy that has x/z"


@needs(NURB_1134, "the 2026-11-29 11:34 Nordschleife drive")
@needs(NURB_1603, "the 2026-11-29 16:03 Nordschleife drive")
def test_the_real_nordschleife_drives_make_a_falling_trend() -> None:
    """The 16:03 drive beat the 11:34 drive, and the row says by how much — from the drives themselves."""
    folders = [folder for folder in sessions.list_session_folders(NURB_1134.parent)
               if folder.name in (NURB_1134.name, NURB_1603.name)]
    assert len(folders) == 2, f"this copy of the rig has {len(folders)} of those folders"
    pb.forget()
    rows = history.pb_history(folders)
    if len(rows) != 2:
        pytest.skip(f"these copies give {len(rows)} rows — a drive has no qualifying lap here")
    earlier, later = rows
    assert [earlier["session_id"], later["session_id"]] == [NURB_1134.name, NURB_1603.name]
    assert (earlier["best_s"], earlier["pb_then_s"], earlier["gap_s"], earlier["was_pb"]) == \
        (_best(NURB_1134), None, None, False)
    assert later["best_s"] == _best(NURB_1603)
    assert later["pb_then_s"] == earlier["best_s"], \
        "the second drive was not measured against the drive that came before it"
    assert later["gap_s"] == round(later["best_s"] - earlier["best_s"], 3)
    assert later["was_pb"] is (later["best_s"] < earlier["best_s"])
    assert later["pb_then"]["session_id"] == NURB_1134.name
    assert later["href"] == f"/session/{NURB_1603.name}?lap={later['lap']}&tab=report"


@needs(MONZA, "the 2026-11-29 21:40 Monza drive")
def test_the_real_monza_card_is_the_lap_the_drive_holds() -> None:
    """28 native laps: the card is the quickest whole one, its own lap number, and the trend is one row.

    The folders are this drive's own ones (`real_drives.own`), never the folder it happens to sit in:
    G41, rig 2026-12-02 — `sessions/` holds all 40 drives, so asking the trend about that folder gave
    twelve track rows where this asks for one.
    """
    folders = own(MONZA)
    pb.forget()
    card = history.pb_card(MONZA, folders=folders)
    if card is None:
        pytest.skip("this copy of the Monza drive has no qualifying lap")
    best = _best(MONZA)
    assert card["time_s"] == best and card["session_id"] == MONZA.name
    assert card["lap"] in [row["number"] for row in pb.qualifying(sessions.summary(MONZA))
                           if float(row["time_s"]) == best]
    assert card["href"] == f"/session/{MONZA.name}?lap={card['lap']}&tab=report"
    rows = history.pb_history(folders)
    assert len({tuple(row["drive_folders"]) for row in rows}) == 1
    assert rows[0]["pb_then_s"] is None and rows[0]["gap_s"] is None
