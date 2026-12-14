"""G40c (rig, 2026-12-02): a drive with no usable lap still gets its corner breakdown against the PB.

The rig's 15:47 Nordschleife drive has no valid lap left — its only flying laps are the invalid
warm-up ones — and with the all-time best ticked Graphs still said "No corner breakdown for lap 3 —
the reference lap has no losses of its own; tick another lap above". On 19:01, whose ★ lap is valid,
the same comparison works, so the sentence was the report of a measurement that had nothing to
measure *from*, printed where the driver asked for a measurement.

Three things are wrong with that, and this file pins each of them:

1. The corner windows were only ever found on the drive's **own reference lap**. A drive whose every
   lap the Report refuses to compare has no reference lap at all, so there were no windows and no
   rows — although the ticked lap is on disk and has corners. `pb_time_went(..., table_from="lap")`
   finds them on the lap being measured.
2. A lap the Report shows but does not compare (a stall inside it, a recording that jumped) was
   refused outright, again with the reference-lap sentence. The Graphs page now measures it and
   prints the Report's own sentence beside the number, so the driver gets the breakdown **with** its
   caveat instead of a refusal that names the wrong cause.
3. The sentence "because this drive's own best is this very lap" was printed for every lap measured
   against the PB. It is said only while the lap *is* the drive's reference.

The synthetic halves build the two shapes; the real half runs on the driver's own 16:03 drive (a lap
its recording jumped inside) through `tests/real_drives.py::drive()`.
"""

from __future__ import annotations

import csv
import json
import re
from pathlib import Path

import pytest
from real_drives import drive, require

from core import serve
from ingest.synthetic import SyntheticTrack, write_session

RING = SyntheticTrack("Test Ring", "GP", 4_300.0, 2, corners=8, corner_radius_m=20.0)

#: The rig's own Nordschleife drives: the crash drive with laps the recording stalled or jumped
#: inside (16:03) and the one that holds the all-time best for the same car and track here (11:34).
JUMPED = drive("2026-11-29_1603_ams2_nurburgring-2020_formula-hitech-gen1-model3-2")
HOLDER = drive("2026-11-29_1134_ams2_nurburgring-2020_formula-hitech-gen1-model3")

#: The old sentence — the one the rig saw on a lap that is not the reference.
OLD_SENTENCE = "the reference lap has no losses of its own"


def _payload(page: str, name: str) -> dict:
    match = re.search(r"const " + name + r" = (\{.*?\});", page, re.S)
    assert match, f"the page carries no {name} payload"
    return json.loads(match.group(1))


def _clear() -> None:
    from laps.read import clear_cache
    from laps import pb as pb_mod
    from analysis import pbcompare

    clear_cache()
    pb_mod.forget()
    pbcompare.forget()


def _ready(monkeypatch, base: Path) -> None:
    monkeypatch.setattr(serve, "SESSIONS_DIR", base)
    monkeypatch.setattr(serve, "_service", None)
    serve._REPORT_CACHE.clear()
    _clear()


def _retime(folder: Path, date_utc: str = "2026-12-01T09:00:00Z") -> Path:
    """One conditions set for every lap and a recording date of its own.

    The date is what keeps two built drives *two drives*: `laps.pb._same_drive` pairs the native and
    SimHub windows of one recording, and two folders written by the same simulator call are otherwise
    the same recording of the same car — the PB would then be "this drive's own lap" (G35c's rule)
    and the tick box under test would not be offered at all.
    """
    meta = json.loads((folder / "session.json").read_text(encoding="utf-8"))
    for lap in meta["laps"]:
        lap["conditions"] = {"label": "dry", "temp_band": "cold"}
    meta["date_utc"] = date_utc
    (folder / "session.json").write_text(json.dumps(meta), encoding="utf-8")
    return folder


def _rescale(folder: Path, factors: dict[int, float]) -> Path:
    """Drive some laps slower, rows and raw stream together, exactly as the G35c fixture does."""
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
    import gzip

    with gzip.open(folder / "raw.csv.gz", "wt", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(raw_rows[0]))
        writer.writeheader()
        writer.writerows(raw_rows)
    (folder / "session.json").write_text(json.dumps(meta), encoding="utf-8")
    return folder


def _stall(folder: Path, laps: list[int], seconds: float = 200.0) -> Path:
    """Stand the recording still inside one lap: the Report's own `not_a_lap` shape.

    `analysis.report._not_lap_reason` names two measured cases on the rig's own drives — a lap the
    recording sat still inside (16:03 lap 8: a 3 889 s gap and a file that calls it a 4 410 s lap) and
    a lap the recording jumped inside. A gap in `t_s` with the distance unbroken is the first of them:
    the lap still covers the whole track, is still typed `timed`, and is still on the page. Raw stream
    and lap file are rewritten together, so the fixture says one thing.
    """
    import gzip

    target = {int(number) for number in laps}
    for path in sorted((folder / "laps").glob("lap_*.csv")):
        number = int(path.stem.split("_")[1])
        if number not in target:
            continue
        with path.open(encoding="utf-8") as handle:
            rows = list(csv.DictReader(handle))
        middle = len(rows) // 2
        for row in rows[middle:]:
            row["t_s"] = f"{float(row['t_s']) + float(seconds):.6f}"
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
    with gzip.open(folder / "raw.csv.gz", "rt", newline="", encoding="utf-8") as handle:
        raw = list(csv.DictReader(handle))
    columns = list(raw[0]) if raw else []
    per_lap: dict[int, list[int]] = {}
    for index, row in enumerate(raw):
        per_lap.setdefault(int(row.get("lap") or 0), []).append(index)
    for number in target:
        indexes = per_lap.get(number) or []
        for index in indexes[len(indexes) // 2:]:
            raw[index]["t_s"] = f"{float(raw[index]['t_s']) + float(seconds):.6f}"
    with gzip.open(folder / "raw.csv.gz", "wt", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns)
        writer.writeheader()
        writer.writerows(raw)
    return folder


@pytest.fixture()
def no_reference(tmp_path, monkeypatch):
    """One drive whose every lap the Report refuses (so it has no reference lap), one with the PB."""
    base = tmp_path / "sessions"
    base.mkdir()
    holder = _retime(_rescale(write_session(base, RING, laps=3, hz=20.0), {1: 0.95, 2: 0.92, 3: 0.94}),
                     "2026-12-01T09:00:00Z")
    stalled = _stall(_retime(_rescale(write_session(base, RING, laps=2, hz=20.0), {2: 1.05}),
                             "2026-12-01T12:00:00Z"), [1, 2])
    _ready(monkeypatch, base)
    yield base, holder, stalled
    serve._REPORT_CACHE.clear()


@pytest.fixture()
def one_bad_lap(tmp_path, monkeypatch):
    """Three laps: the second one's recording jumped, the third one is the drive's reference."""
    base = tmp_path / "sessions"
    base.mkdir()
    holder = _retime(_rescale(write_session(base, RING, laps=3, hz=20.0), {1: 0.95, 2: 0.92, 3: 0.94}),
                     "2026-12-01T09:00:00Z")
    drive_folder = _stall(_retime(_rescale(write_session(base, RING, laps=3, hz=20.0),
                                           {1: 1.10, 2: 1.02, 3: 1.03}),
                                  "2026-12-01T12:00:00Z"), [2])
    _ready(monkeypatch, base)
    yield base, holder, drive_folder
    serve._REPORT_CACHE.clear()


@pytest.fixture()
def client():
    from fastapi.testclient import TestClient

    return TestClient(serve.app)


def _pb(folder: Path):
    from laps import pb as pb_mod
    return pb_mod.personal_best(folder, conditions="same",
                                folders=[path for path in Path(folder).parent.iterdir()
                                         if (path / "session.json").is_file()])


def _bars(page: str) -> list[str]:
    return re.findall(r"<span class='bar-value'>([+-][\d.]+)</span>", page)


# ------------------------------------------------------- (1) a drive with no reference lap at all
def test_a_drive_with_no_usable_lap_still_gets_the_breakdown_against_the_pb(client, no_reference) -> None:
    """The rig's 15:47 shape: no lap the Report will compare, and the all-time best ticked."""
    base, holder, stalled = no_reference
    pb = _pb(holder)
    report = serve.analysis_report(stalled.name)
    assert report.get("reference_lap") is None, \
        "this drive still has a reference lap, so it is not the shape under test"
    ticked = next(entry["number"] for entry in report.get("laps") or []
                  if entry.get("type") == "timed")
    without = client.get(f"/session/{stalled.name}?tab=graphs&laps={ticked}").text
    assert OLD_SENTENCE in without, "the unfixed case does not reproduce here"
    with_pb = client.get(f"/session/{stalled.name}?tab=graphs&laps={ticked}&withpb=1").text
    assert "No corner breakdown" not in with_pb, with_pb[with_pb.find("No corner breakdown"):][:300]
    assert "Time lost per corner" in with_pb, "the ticked PB drew no breakdown"
    assert f"measured against the all-time best PB" in with_pb
    assert _bars(with_pb), "the breakdown against the PB drew no bar"
    assert any(abs(float(value)) > 0.0 for value in _bars(with_pb)), "every bar is zero"
    # the windows came off the ticked lap itself, and the sentence may not claim the lap is the
    # drive's reference — this drive has none
    assert "because this drive's own best is this very lap" not in with_pb
    from analysis.pbcompare import pb_time_went
    went = pb_time_went(serve.analysis_report(stalled.name), pb, folder=stalled, lap=ticked,
                        limit=0, table_from="lap")
    assert went["table_from"] == "lap" and went["rows"], went["note"]
    assert "the reference lap has no losses of its own" not in with_pb


# ------------------------------------------------- (2) a lap the Report shows but does not compare
def test_a_stalled_lap_is_measured_against_the_pb_with_its_caveat(client, one_bad_lap) -> None:
    """The 16:03 drive's own shape: a whole lap the recording jumped inside."""
    base, holder, folder = one_bad_lap
    pb = _pb(holder)
    report = serve.analysis_report(folder.name)
    bad = next((entry for entry in report.get("laps") or []
                if entry.get("not_a_lap") and entry.get("type") == "timed"), None)
    assert bad is not None, "this fixture has no lap the Report refuses to compare"
    without = client.get(f"/session/{folder.name}?tab=graphs&laps={bad['number']}").text
    assert OLD_SENTENCE in without, "the unfixed case does not reproduce here"
    with_pb = client.get(f"/session/{folder.name}?tab=graphs&laps={bad['number']}&withpb=1").text
    assert "No corner breakdown" not in with_pb
    assert "Time lost per corner" in with_pb and _bars(with_pb)
    # the number is never printed without the Report's own sentence about the lap
    assert str(bad["not_a_lap"]).rstrip(".") in with_pb, \
        "the breakdown does not say why the Report withholds this lap's own gap"
    assert "measured against the all-time best PB" in with_pb


def test_a_lap_with_its_own_losses_keeps_the_drives_numbers(client, one_bad_lap) -> None:
    """The rule G35c set is untouched: only a lap with nothing of its own is measured against the PB."""
    base, holder, folder = one_bad_lap
    report = serve.analysis_report(folder.name)
    reference = report.get("reference_lap")
    per_lap = {entry.get("number"): entry for entry in report.get("per_lap") or []}
    other = next(number for number, entry in per_lap.items()
                 if number != reference and entry.get("corners"))
    plain = client.get(f"/session/{folder.name}?tab=graphs&laps={other}").text
    ticked = client.get(f"/session/{folder.name}?tab=graphs&laps={other}&withpb=1").text
    bars_plain = _bars(plain)
    assert bars_plain and _bars(ticked) == bars_plain, \
        "ticking the PB changed a lap that has losses of its own"
    assert "measured against the all-time best" not in ticked


def test_the_report_keeps_its_refusals(one_bad_lap) -> None:
    """`pb_time_went`'s defaults are the Report's: the two new options are the Graphs page's alone."""
    base, holder, folder = one_bad_lap
    from analysis.pbcompare import pb_time_went

    pb = _pb(holder)
    report = serve.analysis_report(folder.name)
    bad = next(entry for entry in report.get("laps") or [] if entry.get("not_a_lap"))
    strict = pb_time_went(report, pb, folder=folder, lap=bad["number"], limit=0)
    assert not strict["rows"] and strict["note"] == str(bad["not_a_lap"]), strict["note"]
    allowed = pb_time_went(report, pb, folder=folder, lap=bad["number"], limit=0, uncharted=True)
    assert allowed["rows"] and allowed["caveat"] == str(bad["not_a_lap"])


# ------------------------------------------------------------------------------- the real drives
def test_the_real_crashed_drive_measures_its_stalled_lap_against_the_pb(monkeypatch) -> None:
    """16:03's own jumped lap, against the PB the 11:34 drive holds — the driver's own data."""
    require(JUMPED, "the 2026-11-29 16:03 Nordschleife recording")
    require(HOLDER, "the 2026-11-29 11:34 Nordschleife recording")
    _ready(monkeypatch, JUMPED.parent)
    pb = _pb(JUMPED)
    if pb is None or Path(pb.folder) == Path(JUMPED):
        pytest.skip(f"the all-time best here is {None if pb is None else pb.folder.name}, not "
                    "another drive — this machine's copies have moved on")
    report = serve.analysis_report(JUMPED.name)
    bad = next((entry for entry in report.get("laps") or []
                if entry.get("not_a_lap") and entry.get("type") == "timed"), None)
    if bad is None:
        pytest.skip("this copy of the 16:03 drive has no jumped lap any more")
    from fastapi.testclient import TestClient
    client = TestClient(serve.app)
    page = client.get(f"/session/{JUMPED.name}?tab=graphs&laps={bad['number']}&withpb=1").text
    assert "No corner breakdown" not in page, page[page.find("No corner breakdown"):][:300]
    assert "Time lost per corner" in page
    assert _bars(page), "the breakdown against the real PB drew no bar"
    assert str(bad["not_a_lap"]).rstrip(".") in page, "the lap's own caveat is missing"


def test_the_real_drive_that_has_its_own_losses_is_untouched(monkeypatch) -> None:
    """19:01's ★ lap has losses of its own: the breakdown is the drive's, with or without the PB."""
    other = drive("2026-11-29_1901_ams2_nurburgring-2020_formula-hitech-gen1-model3")
    require(other, "the 2026-11-29 19:01 Nordschleife recording")
    _ready(monkeypatch, other.parent)
    report = serve.analysis_report(other.name)
    reference = report.get("reference_lap")
    if reference is None:
        pytest.skip("this copy of the 19:01 drive has no reference lap any more")
    per_lap = {entry.get("number"): entry for entry in report.get("per_lap") or []}
    lap = next((number for number, entry in per_lap.items()
                if number != reference and entry.get("corners")), None)
    if lap is None:
        pytest.skip("this copy of the 19:01 drive has no second lap with corners")
    from fastapi.testclient import TestClient
    client = TestClient(serve.app)
    plain = client.get(f"/session/{other.name}?tab=graphs&laps={lap}").text
    ticked = client.get(f"/session/{other.name}?tab=graphs&laps={lap}&withpb=1").text
    assert _bars(plain) and _bars(ticked) == _bars(plain), \
        "ticking the PB changed a real lap that has losses of its own"
    assert "measured against the all-time best" not in ticked


def test_the_sentence_names_the_real_reason_when_it_cannot_measure(monkeypatch) -> None:
    """11:34's out-lap ticked with the PB: a refusal, but never the reference-lap sentence."""
    require(HOLDER, "the 2026-11-29 11:34 Nordschleife recording")
    _ready(monkeypatch, HOLDER.parent)
    pb = _pb(HOLDER)
    if pb is None or Path(pb.folder) == Path(HOLDER):
        pytest.skip(f"the all-time best here is {None if pb is None else pb.folder.name}, not "
                    "another drive — this machine's copies have moved on")
    report = serve.analysis_report(HOLDER.name)
    out_lap = next((entry for entry in report.get("laps") or []
                    if entry.get("type") != "timed"), None)
    if out_lap is None:
        pytest.skip("this copy of the 11:34 drive has no out- or in-lap any more")
    from fastapi.testclient import TestClient
    client = TestClient(serve.app)
    page = client.get(f"/session/{HOLDER.name}?tab=graphs&laps={out_lap['number']}&withpb=1").text
    said = re.search(r"<p class='muted'>No corner breakdown[^<]*</p>", page)
    assert said, "the out-lap with the PB ticked drew a breakdown"
    assert OLD_SENTENCE not in said.group(0), said.group(0)
    assert "pit lane" in said.group(0) or "not a full lap" in said.group(0), said.group(0)
