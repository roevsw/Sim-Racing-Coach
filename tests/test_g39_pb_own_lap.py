"""G39 (driver's decision, v0.3.17 check 2026-12-02): on the drive that holds the PB, that lap says
so — `4 ★ PB` in the lap list on Graphs and Lines, one tick box, and "one dot on ★ PB lap 4" in the
replay.

The defect v0.3.17 left: G35c stopped offering the all-time best a second tick box on its own drive
(one lap, two of the six places), so the 19:55 drive's list read only `4 ★` and nothing on Graphs or
Lines said the lap was the record. The driver's decision: the lap keeps its ★ and gains `PB`; the lap
list still offers one box; and the replay names it the same way.

So the rule is `serve_tabs._own_pb_lap` — the number of *this* drive's lap that is the all-time best,
which is `_pb_own_drive`'s answer (the PB is this drive's own lap: the same folder, or the other
window of the same recording) with `laps.pb`'s own number — used in exactly two places: the tick box's
label (`lap_checkboxes`) and the replay's sentences (`_replay_panel`). Nothing else on either page
changes, and a PB that is *another* drive's lap is still a box of its own reading `PB 7:21.171`.

The rig's 19:55 drive is not in the development checkout, so the synthetic half builds its shape (one drive whose
own ★ lap is the PB, and a slower drive beside it whose PB is that other drive's lap 4). The real half
runs on the driver's own recordings through `tests/real_drives.py::drive()` and takes its answer from
whatever drive holds the PB on this machine — the 16:03 Nordschleife drive here, the 19:55 drive on the
rig — and skips with the reason when the PB is a drive that is not on the machine.
"""

from __future__ import annotations

import csv
import gzip
import json
import re
from pathlib import Path

import pytest
from real_drives import drive, here, require

from core import serve
from ingest.synthetic import SyntheticTrack, write_session

RING = SyntheticTrack("Test Ring", "GP", 4_300.0, 2, corners=8, corner_radius_m=20.0)

#: The real drives that may hold the all-time best on a machine this test runs on: the 16:03
#: Nordschleife drive and the 28-lap Monza drive here, and the rig's 19:55 drive (its lap 4 is the
#: record the driver's decision was made about). `drive()` finds each one wherever it lives.
CANDIDATES = (
    drive("2026-11-29_1603_ams2_nurburgring-2020_formula-hitech-gen1-model3-2"),
    drive("2026-11-29_2140_ams2_monza_formula-hitech-gen1-model3-low-d"),
    drive("2026-12-01_1955_ams2_nurburgring-2020_formula-hitech-gen1-model3"),
)

#: The native Sebring drive holds the rig's PB; its SimHub copy is the same physical lap (G40(a)).
SEBRING_NATIVE = drive("2026-12-01_1245_ams2_sebring_formula-hitech-gen1-model3-3")
SEBRING_SIMHUB = drive("2026-12-01_1245_ams2_sebring_formula-hitech-gen1-model3-2")

#: The Imola pair in the development checkout: the native window holds the PB of the two.
IMOLA_NATIVE = drive("2026-11-30_0014_ams2_imolaams2_formula-hitech-gen1-model3-3")
IMOLA_SIMHUB = drive("2026-11-30_0014_ams2_imolaams2_formula-hitech-gen1-model3-2")


def _payload(page: str, name: str) -> dict:
    """The JSON a tab embeds for its script: `const DATA = {...};` / `const REPLAY = {...};`."""
    match = re.search(r"const " + name + r" = (\{.*?\});", page, re.S)
    assert match, f"the page carries no {name} payload"
    return json.loads(match.group(1))


def _chips(page: str) -> dict[int, str]:
    """Every lap tick box as the driver reads it: lap number → the words after the number."""
    chips: dict[int, str] = {}
    for chip in re.findall(r"<label class='lapbox[^']*'>(.*?)</label>", page, re.S):
        match = re.search(r"name='laps' value='(\d+)'", chip)
        if match is None:
            continue
        text = re.sub(r"<[^>]+>", "", chip.split(">", 1)[1])
        chips[int(match.group(1))] = " ".join(text.split())
    return chips


def _retime(folder: Path, *, conditions: dict | None = None, date_utc: str | None = None) -> Path:
    meta = json.loads((folder / "session.json").read_text(encoding="utf-8"))
    for lap in meta["laps"]:
        if conditions is not None:
            lap["conditions"] = dict(conditions)
    if date_utc:
        meta["date_utc"] = date_utc
    (folder / "session.json").write_text(json.dumps(meta), encoding="utf-8")
    return folder


def _rescale(folder: Path, factors: dict[int, float]) -> Path:
    """Drive some laps of `folder` slower, rows and raw stream together.

    Scaling only `session.json` would leave the rows saying the old pace — the Report measures on the
    rows' clock, so the lap the page stars and the lap `laps.pb` calls quickest would disagree. The
    synthetic writer drives every lap at one pace, so `factors` is the only way to make one lap the
    lap to beat: `{1: 1.05, 2: 1.04, 3: 1.03}` leaves lap 4 quickest.
    """
    meta = json.loads((folder / "session.json").read_text(encoding="utf-8"))
    raw_rows: list[dict] = []
    for path in sorted((folder / "laps").glob("lap_*.csv")):
        number = int(path.stem.split("_")[1])
        factor = float(factors.get(number, 1.0))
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


def _ready(monkeypatch, base: Path) -> None:
    """Point the app at these folders for one test, and drop every cache that could hold them."""
    from laps import pb as pb_mod
    from laps.read import clear_cache

    monkeypatch.setattr(serve, "SESSIONS_DIR", base)
    monkeypatch.setattr(serve, "_service", None)
    serve._REPORT_CACHE.clear()
    clear_cache()
    pb_mod.forget()


def _pb(folder: Path):
    """The PB the page itself would show for `folder`: over the drives in its own sessions folder."""
    from laps import pb as pb_mod
    return pb_mod.personal_best(folder, conditions="same",
                                folders=[path for path in Path(folder).parent.iterdir()
                                         if (path / "session.json").is_file()])


def _clock(seconds: float) -> str:
    minutes, rest = divmod(float(seconds), 60)
    return f"{int(minutes)}:{rest:06.3f}"


@pytest.fixture()
def drives(tmp_path, monkeypatch):
    """A slow drive of three laps and a quick one of four, whose lap 4 is the all-time best.

    The rig's shape: 19:55 holds the PB on its own lap 4, and the 15:47 drive beside it lists no lap
    4 at all — so one drive's PB is a lap of its own, and the other's is a lap of another drive.
    """
    base = tmp_path / "sessions"
    base.mkdir()
    dry = {"label": "dry", "temp_band": "cold"}
    older = _rescale(_retime(write_session(base, RING, laps=3, hz=20.0), conditions=dry,
                             date_utc="2026-12-01T09:00:00Z"),
                     {1: 1.12, 2: 1.11, 3: 1.10})
    newer = _rescale(_retime(write_session(base, RING, laps=4, hz=20.0), conditions=dry,
                             date_utc="2026-12-01T19:55:00Z"),
                     {1: 1.05, 2: 1.04, 3: 1.03})
    _ready(monkeypatch, base)
    yield base, older, newer
    serve._REPORT_CACHE.clear()


@pytest.fixture()
def client(drives):
    from fastapi.testclient import TestClient

    return TestClient(serve.app)


def _timed(report: dict, *, without: int | None = None) -> list[int]:
    return [entry["number"] for entry in report.get("laps") or []
            if entry.get("type") == "timed" and entry.get("number") != without]


# ------------------------------------------------ 1. the lap list on Graphs and on Lines says it
def test_the_lap_list_names_the_pb_on_the_drive_that_holds_it(client, drives) -> None:
    """The rig's 19:55 drive: `4 ★` becomes `4 ★ PB`, and there is still exactly one box for it."""
    base, older, newer = drives
    pb = _pb(newer)
    assert pb is not None and Path(pb.folder) == newer, pb
    report = serve.analysis_report(newer.name)
    assert report["best_lap"] == pb.lap, "the drive's ★ lap is not its PB"
    for tab in ("graphs", "lines"):
        page = client.get(f"/session/{newer.name}?tab={tab}").text
        chips = _chips(page)
        assert chips.get(pb.lap, "").startswith(f"{pb.lap} ★ PB"), (tab, chips)
        # one box for that lap, and no second one for the PB
        assert page.count(f"name='laps' value='{pb.lap}'") == 1, f"{tab}: two boxes for one lap"
        assert "pbbox" not in page and "name='withpb'" not in page, \
            f"{tab}: the PB box is offered on the drive that holds it"
        # every other lap is untouched: no other chip gained the PB mark
        assert [number for number, said in chips.items() if " PB" in said] == [pb.lap], (tab, chips)
        assert len(chips) == len(_timed(report)), f"{tab}: a tick box went missing"


def test_the_pb_lap_is_not_labelled_on_a_drive_whose_pb_belongs_to_another(client, drives) -> None:
    """The rule is "on its own drive", not "always": the slower drive still gets the PB's own box."""
    base, older, newer = drives
    pb = _pb(older)
    assert pb is not None and Path(pb.folder) == newer, pb
    for tab in ("graphs", "lines"):
        page = client.get(f"/session/{older.name}?tab={tab}").text
        chips = _chips(page)
        assert not any(" PB" in said for said in chips.values()), (tab, chips)
        # and the all-time best is still the box of its own, named by its clock (G35c)
        assert "pbbox" in page and "name='withpb'" in page, f"{tab}: the PB's box is gone"
        assert f"PB {_clock(pb.time_s)}" in page, f"{tab}: the PB lost its own name"


# ------------------------------------------------------------- 2. the replay says the same thing
def test_the_replay_names_the_pb_lap_the_way_the_list_does(client, drives) -> None:
    """The driver's sentence, to the word: "one dot on ★ PB lap 4"."""
    base, older, newer = drives
    pb = _pb(newer)
    report = serve.analysis_report(newer.name)
    other = _timed(report, without=pb.lap)[0]
    page = client.get(f"/session/{newer.name}?tab=lines&laps={pb.lap},{other}").text
    replay = _payload(page, "REPLAY")
    assert replay["ready"] is True, replay.get("reason")
    said = f"★ PB lap {pb.lap}"
    assert f"one dot on {said} and one on lap {other}" in replay["start_text"], replay["start_text"]
    assert said in replay["end_text"], replay["end_text"]
    assert f"★ lap {pb.lap}" not in replay["start_text"].replace(said, ""), replay["start_text"]
    # the dot itself carries the same name, so the sentence and the map cannot disagree
    entry = next(lap for lap in replay["laps"] if lap["number"] == pb.lap)
    assert entry["name"] == f"PB lap {pb.lap}", entry
    assert entry["pb"] is False, entry          # it is this drive's own lap, not a copy of one
    assert f"one dot on {said}" in page, "the bar's own state line lost the sentence"


def test_the_replay_on_another_drive_still_names_the_pb_by_its_clock(client, drives) -> None:
    """Nothing here renames a PB that is another drive's lap: it keeps `PB 2:xx.xxx` (G35c)."""
    base, older, newer = drives
    pb = _pb(older)
    report = serve.analysis_report(older.name)
    other = _timed(report)[0]
    page = client.get(f"/session/{older.name}?tab=lines&laps={other}&withpb=1").text
    replay = _payload(page, "REPLAY")
    assert f"PB {_clock(pb.time_s)}" in replay["start_text"], replay["start_text"]
    assert "★ PB lap" not in replay["start_text"], replay["start_text"]
    assert all(lap.get("pb") or "PB " not in lap["name"] for lap in replay["laps"]), replay["laps"]


# ------------------------------------------------------------------------- 3. the driver's drive
def _pb_owner_here() -> Path:
    """The candidate drive that holds the PB on this machine — or a skip saying which drive does.

    A test takes its answer from the machine it runs on (the rule of `tests/real_drives.py`): here
    that is the 16:03 Nordschleife drive, on the rig the 19:55 drive whose lap 4 the driver asked
    about. When the PB belongs to a drive the machine does not carry, the test says so and stops.
    """
    present = [folder for folder in CANDIDATES if here(folder)]
    if not present:
        pytest.skip("no drive that could hold the all-time best is in sessions/ or .scratch/ here")
    for folder in present:
        candidate = _pb(folder)
        if candidate is not None and Path(candidate.folder) == Path(folder):
            return Path(folder)
    pb = _pb(present[0])
    pytest.skip(f"the PB here is {None if pb is None else pb.folder.name}, not one of "
                f"{[folder.name for folder in present]} — this checkout's drives do not hold it")
    raise AssertionError("unreachable")


def test_the_real_drive_that_holds_the_pb_labels_it_pb(monkeypatch) -> None:
    """The driver's own recording: `10 ★ PB` in the list, and `one dot on ★ PB lap 10` in the replay."""
    owner = _pb_owner_here()
    require(owner, "the drive that holds the all-time best")
    _ready(monkeypatch, Path(owner).parent)
    pb = _pb(owner)
    if pb is None or Path(pb.folder) != Path(owner):
        pytest.skip(f"the PB here is {None if pb is None else pb.folder.name}, not this drive")
    from fastapi.testclient import TestClient

    client = TestClient(serve.app)
    report = serve.analysis_report(Path(owner).name)
    assert report["best_lap"] == pb.lap, "the drive's ★ lap is not the PB"
    for tab in ("graphs", "lines"):
        page = client.get(f"/session/{Path(owner).name}?tab={tab}").text
        chips = _chips(page)
        assert chips.get(pb.lap, "").startswith(f"{pb.lap} ★ PB"), (tab, chips)
        assert "pbbox" not in page and "name='withpb'" not in page, \
            f"{tab}: the PB box is offered on the drive that holds it"
        assert [number for number, said in chips.items() if " PB" in said] == [pb.lap], (tab, chips)
    other = _timed(report, without=pb.lap)
    if not other:
        pytest.skip(f"{Path(owner).name} lists one timed lap, which a replay needs two of")
    page = client.get(f"/session/{Path(owner).name}?tab=lines&laps={pb.lap},{other[-1]}").text
    replay = _payload(page, "REPLAY")
    if replay["ready"] is not True:
        pytest.skip(f"{Path(owner).name}: the replay cannot drive these laps — {replay.get('reason')}")
    assert f"★ PB lap {pb.lap}" in replay["start_text"], replay["start_text"]
    assert f"★ PB lap {pb.lap}" in replay["end_text"], replay["end_text"]


def test_the_real_other_window_of_the_pb_drive_labels_it_pb_too(monkeypatch) -> None:
    """`laps.pb` calls the native and SimHub windows of one recording one drive, so both say it.

    The rig's Sebring pair is that shape (the PB is native `…-3` lap 8, and SimHub `…-2` timed the
    same lap at 130.880) — G40(a) is about the Report of that copy. Here the pair in the checkout is
    Imola: the native window holds the PB and the SimHub window is the copy of the same drive. The
    copy's Graphs tab must call its own lap 3 the PB, not offer it a PB box beside it.
    """
    pair = [Path(folder) for folder in (IMOLA_NATIVE, IMOLA_SIMHUB, SEBRING_NATIVE, SEBRING_SIMHUB)
            if here(folder)]
    # one drive, two windows: `…-2` (SimHub) and `…-3` (native) share everything before the suffix
    groups: dict[str, list[Path]] = {}
    for folder in pair:
        groups.setdefault(folder.name.rsplit("_", 1)[0], []).append(folder)
    others = [(folder, siblings) for siblings in groups.values() if len(siblings) > 1
              for folder in siblings]
    if not others:
        pytest.skip("neither window of a two-window drive is in sessions/ or .scratch/ here")
    _ready(monkeypatch, others[0][0].parent)
    checked = 0
    for folder, siblings in others:
        pb = _pb(folder)
        if pb is None or Path(pb.folder) == folder:
            continue                     # this window holds the PB itself: the first test's case
        if Path(pb.folder) not in siblings:
            continue                     # the PB is another drive here, not the other window
        from fastapi.testclient import TestClient
        page = TestClient(serve.app).get(f"/session/{folder.name}?tab=graphs").text
        chips = _chips(page)
        assert chips.get(pb.lap, "").startswith(f"{pb.lap} ★ PB"), (folder.name, chips)
        assert "pbbox" not in page and "name='withpb'" not in page, \
            f"{folder.name}: the PB box is offered on the copy of the drive that holds it"
        checked += 1
    if not checked:
        pb = _pb(others[0][0])
        pytest.skip(f"the PB here is {None if pb is None else pb.folder.name}, whose other window "
                    "this checkout does not carry")
