"""G35c (rig, 2026-12-03): the all-time best is named "PB", never by a lap number of a drive it is
not in — and it is not offered twice on its own drive.

The driver's three measured faults:

1. **the name.** On the 15:47 drive the replay said "one dot on ★ lap 2 and one on lap 4" and the
   Graphs hover said "lap 4 -13.98 s". Lap 4 of that drive is a lap the driver **deleted**: the PB came from
   the 19:55 drive, where it really is lap 4, and the page printed the PB's own number as though it
   were a lap of the drive on screen. The PB must read "PB" (or "PB 7:21.171") in the replay's
   sentences, in the hover box and in the readout.
2. **twice on its own drive.** On the 19:55 drive the lap list offered `lap 4 ★` **and**
   `PB 7:21.171, 1 Dec 19:55` — one lap, two of the six tick places. The lap already wears the ★ and
   the Report already marks it `PB`, so the box is left out there; and `?withpb=1` still cannot draw
   that lap a second time.
3. **the breakdown.** With the PB ticked, Graphs said "No corner breakdown for lap N — the reference
   lap has no losses of its own"; with the all-time best on the page it must measure that lap against
   the PB (the comparison the Report's `vs all-time best` switch already makes).

The synthetic half is two drives on one ring so the two lap numbers really collide; the real half
runs on the driver's own recordings through `tests/real_drives.py::drive()` (never a `.scratch`
path), and takes its expected answer from the drive as it is on this machine.
"""

from __future__ import annotations

import csv
import gzip
import json
import re
from pathlib import Path

import pytest
from real_drives import drive, require

from core import serve
from ingest.synthetic import SyntheticTrack, write_session

RING = SyntheticTrack("Test Ring", "GP", 4_300.0, 2, corners=8, corner_radius_m=20.0)

#: The rig's own drives, by name — the two the faults were measured on and the 28-lap Monza drive.
NORDSCHLEIFE = drive("2026-11-29_1134_ams2_nurburgring-2020_formula-hitech-gen1-model3")
MONZA = drive("2026-11-29_2140_ams2_monza_formula-hitech-gen1-model3-low-d")


def _payload(page: str, name: str) -> dict:
    """The JSON a tab embeds for its script: `const DATA = {...};` / `const REPLAY = {...};`."""
    match = re.search(r"const " + name + r" = (\{.*?\});", page, re.S)
    assert match, f"the page carries no {name} payload"
    return json.loads(match.group(1))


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
    rows' clock, and the two drives would then agree for the wrong reason. The synthetic writer drives
    every lap at one pace, so `factors` is the only way to make one lap of a drive quicker than the
    other: `{1: 1.03}` makes lap 2 the lap to beat.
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


def _clear() -> None:
    """Every cache that could hold the old pace of these folders."""
    from laps.read import clear_cache
    from laps import pb as pb_mod
    clear_cache()
    pb_mod.forget()


def _ready(monkeypatch, base: Path) -> None:
    """Point the app at these folders for one test, and drop every cache that could hold them."""
    monkeypatch.setattr(serve, "SESSIONS_DIR", base)
    monkeypatch.setattr(serve, "_service", None)
    serve._REPORT_CACHE.clear()
    _clear()


@pytest.fixture()
def drives(tmp_path, monkeypatch):
    """An earlier slow drive (three laps) and a later quick one (two), the quick one's lap 2 the PB.

    The two lap numbers collide on purpose: the PB is lap 2 of the later drive and lap 2 of the
    earlier drive is a real lap of the drive on screen — the rig's 15:47/19:55 pair exactly, except
    that the rig had deleted its lap 4.
    """
    base = tmp_path / "sessions"
    base.mkdir()
    cold = {"label": "dry", "temp_band": "cold"}
    older = _rescale(_retime(write_session(base, RING, laps=3, hz=20.0), conditions=cold,
                             date_utc="2026-12-01T09:00:00Z"),
                     {1: 1.12, 2: 1.10, 3: 1.09})
    newer = _rescale(_retime(write_session(base, RING, laps=2, hz=20.0), conditions=cold,
                             date_utc="2026-12-01T12:00:00Z"),
                     {1: 1.03})
    _ready(monkeypatch, base)
    yield base, older, newer
    serve._REPORT_CACHE.clear()


@pytest.fixture()
def client(drives):
    from fastapi.testclient import TestClient

    return TestClient(serve.app)


def _pb(folder: Path):
    from laps import pb as pb_mod
    return pb_mod.personal_best(folder, conditions="same",
                               folders=[path for path in Path(folder).parent.iterdir()
                                        if (path / "session.json").is_file()])


def _clock(seconds: float) -> str:
    minutes, rest = divmod(float(seconds), 60)
    return f"{int(minutes)}:{rest:06.3f}"


def _reference(report: dict) -> int:
    """The drive's reference lap: the one lap of it that has no losses of its own."""
    return int(report["reference_lap"])


# --------------------------------------------------------- (1) the PB is named by its own clock
def test_the_replay_names_the_pb_and_never_a_lap_number_of_this_drive(client, drives) -> None:
    """The rig's own sentence: "one dot on ★ lap 2 and one on lap 4" — where lap 4 is not this drive.

    Here the drive on screen has a lap 2 and the PB is the *other* drive's lap 2, so the number is
    not merely missing, it is wrong: the sentence has to name the PB by its clock.
    """
    base, older, newer = drives
    pb = _pb(older)
    assert pb is not None and Path(pb.folder) == newer, pb
    report = serve.analysis_report(older.name)
    ticked = next(number for number in (entry["number"] for entry in report["laps"])
                  if number != pb.lap)
    page = client.get(f"/session/{older.name}?tab=lines&laps={ticked}&withpb=1").text
    replay = _payload(page, "REPLAY")
    assert replay["ready"] is True, replay.get("reason")
    said = f"PB {_clock(pb.time_s)}"
    assert said in replay["start_text"], replay["start_text"]
    assert said in replay["end_text"], replay["end_text"]
    assert f"one on lap {pb.lap}" not in replay["start_text"], \
        f"the PB is named by a lap number of this drive: {replay['start_text']}"
    # the dot carries the name and its own identity, so its clock cannot be this drive's lap 2's
    entry = next(lap for lap in replay["laps"] if lap.get("pb"))
    assert entry["name"] == said and entry["number"] == pb.lap, entry
    assert str(entry["key"]).startswith("pb:"), entry
    plain = [lap["name"] for lap in replay["laps"] if not lap.get("pb")]
    assert all(name.startswith("lap ") for name in plain), plain


def test_the_graphs_payload_and_the_drawing_name_the_pb_by_its_clock(client, drives) -> None:
    """The hover box and the readout read `entry.name` — the same one Python answer (G35c)."""
    base, older, newer = drives
    pb = _pb(older)
    page = client.get(f"/session/{older.name}?tab=graphs&laps=1&withpb=1").text
    data = _payload(page, "DATA")
    entry = next(lap for lap in data["laps"] if lap.get("pb"))
    assert entry["name"] == f"PB {_clock(pb.time_s)}", entry
    assert entry["key"] and entry["number"] == pb.lap, entry
    # the legend draws the entry twice over: one chip for the ticked lap, one for the PB, and the
    # PB's chip is the only thing on the page that could read "lap 2" — it must not
    legend = page.split("<div class='legend'>", 1)[1].split("</div>", 1)[0]
    assert "lap " + str(pb.lap) not in legend, legend
    # the legend still prints the caller's label, and nothing here renames a plain lap
    assert f"PB {_clock(pb.time_s)}, " in page, "the legend lost the PB's label"
    assert "lap 1 " in legend, "the ticked lap lost its number"


def test_the_shipped_script_names_the_pb_and_leaves_a_lap_alone() -> None:
    """`lapName` is the page's own code, executed: `PB 7:21.171` for a flagged entry, `lap 4` else."""
    quickjs = pytest.importorskip("quickjs")
    from core import serve_tabs

    script = serve_tabs._GRAPH_JS
    block = script[script.index("function lapName"):script.index("function seriesFor")]
    context = quickjs.Context()
    context.eval(block)
    assert context.eval("lapName({number: 4, pb: true, name: 'PB 7:21.171'})") == "PB 7:21.171"
    assert context.eval("lapName({number: 4, pb: true})") == "PB"
    assert context.eval("lapName({number: 4})") == "lap 4"
    # both the readout and the hover box are drawn through it — never through the raw number
    assert script.count("lapName(lap)") >= 2, "the readout or the hover box still prints the number"
    assert "'lap ' + lap.number + star" not in script


# --------------------------------------------- (2) one lap is one place in the tick list
def test_the_pb_box_is_not_offered_on_the_drive_that_holds_it(client, drives) -> None:
    """The rig's 19:55 drive: `lap 4 ★` and `PB 7:21.171, 1 Dec 19:55` were the same lap twice."""
    base, older, newer = drives
    pb = _pb(newer)
    assert pb is not None and Path(pb.folder) == newer, pb
    report = serve.analysis_report(newer.name)
    assert report["best_lap"] == pb.lap, "the drive's ★ lap is not the PB"
    for tab in ("graphs", "lines"):
        page = client.get(f"/session/{newer.name}?tab={tab}").text
        assert "pbbox" not in page, f"{tab}: the PB box is offered on the PB's own drive"
        assert "type='checkbox' name='withpb'" not in page
        assert f"</a>" in page
    # and the lap it would have drawn is still in the list, wearing the ★
    page = client.get(f"/session/{newer.name}?tab=graphs").text
    assert f"{pb.lap} ★" in page, "the PB's own lap lost its ★"


def test_a_url_that_ticks_the_pb_on_its_own_drive_still_draws_it_once(client, drives) -> None:
    """`?laps=2&withpb=1` on the PB's own drive: one entry for that lap, and no flagged second one."""
    base, older, newer = drives
    pb = _pb(newer)
    page = client.get(f"/session/{newer.name}?tab=graphs&laps={pb.lap}&withpb=1").text
    data = _payload(page, "DATA")
    entries = [lap for lap in data["laps"] if lap["number"] == pb.lap]
    assert len(entries) == 1, f"the same lap is drawn {len(entries)} times: {entries}"
    assert not entries[0].get("pb"), "the drive's own lap was re-added as the PB"
    assert "legenditem pblegend" not in page
    lines = _payload(client.get(f"/session/{newer.name}?tab=lines&laps={pb.lap}&withpb=1").text,
                     "LINES")
    drawn = [lap for lap in lines["laps"] if lap["number"] == pb.lap]
    assert len(drawn) == 1 and not drawn[0].get("pb"), drawn


def test_another_drives_pb_is_still_a_box_of_its_own(client, drives) -> None:
    """The rule is "not on its own drive", not "never": on the earlier drive the box is there."""
    base, older, newer = drives
    page = client.get(f"/session/{older.name}?tab=graphs").text
    assert "type='checkbox' name='withpb'" in page
    assert "pbbox" in page
    ticked = client.get(f"/session/{older.name}?tab=graphs&withpb=1").text
    assert "legenditem pblegend" in ticked


# ------------------------------------- (3) the breakdown measures the reference against the PB
def test_the_corner_breakdown_is_measured_against_the_pb_when_it_is_ticked(client, drives) -> None:
    """The ticked lap is the drive's reference: no losses of its own, so measure it against the PB."""
    base, older, newer = drives
    pb = _pb(older)
    report = serve.analysis_report(older.name)
    reference = _reference(report)
    # only the ★ lap is ticked — the rig's own case: the reference measured against itself has no
    # losses of its own, so the waterfall had nothing to draw and said so
    without = client.get(f"/session/{older.name}?tab=graphs&laps={reference}").text
    assert "No corner breakdown" in without, "the unfixed case does not reproduce here"
    with_pb = client.get(f"/session/{older.name}?tab=graphs&laps={reference}&withpb=1").text
    assert "No corner breakdown" not in with_pb, "the ticked PB still greets a driver with a refusal"
    assert "Time lost per corner" in with_pb
    assert f"measured against the all-time best PB {_clock(pb.time_s)}" in with_pb, \
        "the breakdown does not say which lap is the yardstick"
    bars = re.findall(r"<button class='bar' data-zoom='[^']*' title='([^']*)'", with_pb)
    assert bars, "the breakdown drew no bar against the PB"
    assert any(abs(float(value)) > 0.0 for value in re.findall(r"<span class='bar-value'>([+-][\d.]+)",
                                                                with_pb)), \
        "every bar against the PB is zero"
    # the statement is the Report's own comparison, corner for corner: the bars partition the gap,
    # and the gap the sentence states is the PB's, not the drive's `delta_s` (which is 0.000 for the
    # reference lap — measured against itself)
    from analysis.pbcompare import pb_time_went
    went = pb_time_went(report, pb, folder=older, lap=reference, limit=0)
    total = went["summary"]["total_s"]
    values = [float(value) for value in
              re.findall(r"<span class='bar-value'>([+-][\d.]+)", with_pb)]
    said = re.search(r"\(the lap itself is ([+-][\d.]+) s, so ([+-][\d.]+) s is unaccounted\)", with_pb)
    assert said, "the breakdown does not say the lap's gap"
    assert float(said.group(1)) == pytest.approx(total, abs=0.002), (total, said.group(0))
    assert float(said.group(2)) == pytest.approx(total - sum(values), abs=0.05), (values, said.group(0))


# ----------------------------------------------------------------------------- the real drives
def _real_pb(folder: Path):
    """The PB for a real drive, over the drives beside it — the answer the page itself gets."""
    from laps import pb as pb_mod
    return pb_mod.personal_best(folder, conditions="same",
                               folders=[path for path in Path(folder).parent.iterdir()
                                        if (path / "session.json").is_file()])


def test_the_real_drive_that_holds_the_pb_offers_it_once(monkeypatch) -> None:
    """The 28-lap Monza drive: its own best lap is the PB, so the list must not offer it twice."""
    require(MONZA, "the 2026-11-29 Monza recording")
    _ready(monkeypatch, MONZA.parent)
    pb = _real_pb(MONZA)
    if pb is None or Path(pb.folder) != Path(MONZA):
        pytest.skip(f"the PB here is {None if pb is None else pb.folder.name}, not this drive — the "
                    "rig's own copy has moved on")
    from fastapi.testclient import TestClient
    client = TestClient(serve.app)
    page = client.get(f"/session/{MONZA.name}?tab=graphs").text
    assert "pbbox" not in page, "the PB box is offered on the drive that holds the PB"
    assert f"{pb.lap} ★" in page, "the drive's own ★ lap is missing from the list"
    ticked = client.get(f"/session/{MONZA.name}?tab=graphs&laps={pb.lap}&withpb=1").text
    data = _payload(ticked, "DATA")
    assert len([lap for lap in data["laps"] if lap["number"] == pb.lap]) == 1


def test_the_real_nordschleife_replay_names_the_pb_from_the_other_drive(monkeypatch) -> None:
    """11:34 is 4 laps of the 25 km ring; its PB is the 16:03 drive's lap — never "lap 10" here."""
    require(NORDSCHLEIFE, "the 2026-11-29 11:34 Nordschleife recording")
    _ready(monkeypatch, NORDSCHLEIFE.parent)
    pb = _real_pb(NORDSCHLEIFE)
    if pb is None or Path(pb.folder) == Path(NORDSCHLEIFE):
        pytest.skip("this drive holds its own PB on this machine")
    report = serve.analysis_report(NORDSCHLEIFE.name)
    drivable = [entry["number"] for entry in report.get("laps") or []
                if entry.get("type") == "timed" and entry.get("number") != pb.lap]
    if not drivable:
        pytest.skip("this drive has one timed lap, which the PB comparison needs two of")
    from fastapi.testclient import TestClient
    page = TestClient(serve.app).get(
        f"/session/{NORDSCHLEIFE.name}?tab=lines&laps={drivable[0]}&withpb=1").text
    replay = _payload(page, "REPLAY")
    said = f"PB {_clock(pb.time_s)}"
    assert said in replay["start_text"], replay["start_text"]
    assert said in replay["end_text"], replay["end_text"]
    assert f"lap {pb.lap} " not in replay["end_text"], replay["end_text"]
    entry = next(lap for lap in replay["laps"] if lap.get("pb"))
    assert entry["name"] == said and entry["key"], entry
