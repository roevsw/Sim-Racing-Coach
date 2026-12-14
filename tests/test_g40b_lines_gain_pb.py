"""G40 (b) (rig check of v0.3.17, 2026-12-02): with the PB ticked, the Lines heading names the PB.

The rig's 15:47 drive keeps one lap — its lap 3, the invalid one — and the lap to beat is in another
drive. With that lap and the PB ticked, the coloured map was measured against the only lap it had,
so the page read **"Time gained and lost — lap 3 against lap 3"**: a lap compared with itself, the
whole map neutral grey and an elapsed zero it never drove. The driver's sentence: *it should say
"against the PB"* — and the colouring has to be the comparison the driver asked for, or the heading would be
the only thing that changed.

So the analysis layer can now be given the reference from **another drive** (`charts.gain_map(...,
against=(folder, lap))`, read by the same `load_chart_laps` as this drive's laps), and the Lines tab
uses it exactly when the drive on screen has no lap of its own to compare with and the PB is ticked:

* the heading reads "against the PB";
* the sentence under it says how far off the PB the lap was at the line ("lap 3: 36.733 s behind the
  PB at the line"), in Python and in the page's own script, before and after a click;
* the lap-number collision cannot bite: the PB's number is its own drive's (here lap 3 of both
  drives), and the row of *this* drive's lap 3 is still coloured, still compared, never called the
  reference;
* a drive that has a second lap of its own keeps its own reference — the map on 19:01, and every
  other page, is what it was.

The 15:47 drive itself is not in the repository, so its shape is built synthetically to the rig's
numbers (one invalid lap 3, the PB in a second drive) and the same defect is then shown on the rig's
own 11:34 Nordschleife drive through `tests/real_drives.py::drive()`.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from real_drives import drive, here

from core import manage, serve
from ingest.synthetic import SyntheticTrack, write_session
from test_g2b_gain_map import DOM, _draw

RING = SyntheticTrack("Test Ring", "GP", 4_300.0, 2, corners=8, corner_radius_m=20.0)

#: The rig's 11:34 Nordschleife drive: two timed laps of its own, so ticking one of them leaves the
#: map with nothing of this drive to compare with — the 15:47 shape, on a drive that is here.
NORDSCHLEIFE = drive("2026-11-29_1134_ams2_nurburgring-2020_formula-hitech-gen1-model3")


# --------------------------------------------------------------------------------------------- helpers
def _retime(folder: Path, date_utc: str) -> Path:
    """The drive's own timestamp: `laps.pb` tells two drives apart by it, not by the folder name."""
    meta = json.loads((folder / "session.json").read_text(encoding="utf-8"))
    meta["date_utc"] = date_utc
    (folder / "session.json").write_text(json.dumps(meta), encoding="utf-8")
    return folder


def _clear() -> None:
    """Every cache that could hold a folder's verdicts, its report or the PB it came from."""
    from laps import pb as pb_mod
    from laps.read import clear_cache

    clear_cache()
    pb_mod.forget()
    serve._REPORT_CACHE.clear()


def _ready(monkeypatch, base: Path) -> None:
    monkeypatch.setattr(serve, "SESSIONS_DIR", base)
    monkeypatch.setattr(serve, "_service", None)
    _clear()


def _pb(folder: Path):
    """The PB the page itself would offer this drive: every sibling drive is a candidate."""
    from laps import pb as pb_mod
    from core.session import list_session_folders

    return pb_mod.personal_best(folder, conditions="same",
                                folders=list_session_folders(folder.parent))


def _payload(page: str, name: str) -> dict:
    match = re.search(r"const " + name + r" = (\{.*?\});</script>", page, re.S)
    assert match, f"the page carries no {name} payload"
    return json.loads(match.group(1))


def _heading(page: str) -> str:
    match = re.search(r"<h3 id='gainhead'>(.*?)</h3>", page, re.S)
    assert match, "the Lines tab has no coloured-map heading"
    return match.group(1)


def _panel(page: str) -> str:
    """The Lines tab's coloured-map panel, from its heading to the end of its script."""
    return page.split("id='gainhead'", 1)[1]


@pytest.fixture()
def pair(tmp_path, monkeypatch):
    """The rig's 15:47 shape: one invalid lap 3, and the PB in a second drive's lap 3.

    Both lap numbers are 3 on purpose. The rig's 15:47 drive keeps lap 3 and the 19:55 drive's lap 4
    is the PB; here the collision is sharper still, so a page that treats the PB's number as a lap of
    the drive on screen is caught rather than tolerated.
    """
    from fastapi.testclient import TestClient

    base = tmp_path / "sessions"
    base.mkdir()
    slow = write_session(base, RING, laps=3, spin_lap=3, hz=20.0)     # laps 1-3, the third spun
    _retime(slow, "2026-11-29T15:47:00Z")
    slow = slow.rename(base / "2026-11-29_1547_ams2_nurburgring-2020_formula-hitech-gen1-model3")
    manage.delete_laps(slow, [1, 2])                                  # one lap left: 3, invalid
    quick = write_session(base, RING, laps=3, hz=20.0)
    _retime(quick, "2026-11-29T19:55:00Z")
    quick = quick.rename(base / "2026-11-29_1955_ams2_nurburgring-2020_formula-hitech-gen1-model3")
    manage.delete_laps(quick, [1, 2])                                 # the PB drive: lap 3
    _ready(monkeypatch, base)
    yield base, slow, quick
    _clear()


@pytest.fixture()
def client(pair):
    from fastapi.testclient import TestClient

    return TestClient(serve.app)


# ------------------------------------------------------------------------- the drive with one lap
def test_the_1547_drive_is_measured_against_the_pb_not_against_itself(client, pair) -> None:
    """The rig's sentence, in the driver's words: "against the PB" — and the map behind it too."""
    base, slow, quick = pair
    pb = _pb(slow)
    assert pb is not None and Path(pb.folder) == quick, "the PB is not the second drive"
    assert pb.lap == 3, "the fixture lost the lap-number collision it exists for"
    page = client.get(f"/session/{slow.name}?tab=lines&laps=3&withpb=1").text
    assert _heading(page) == "Time gained and lost — lap 3 against the PB", _heading(page)
    gain = _payload(page, "GAIN")
    assert gain.get("reference_name") == "the PB", gain.get("reference_name")
    assert gain["reference"] == 3 and [row["number"] for row in gain["laps"]] == [3]
    row = gain["laps"][0]
    assert row["total_s"] is not None and row["total_s"] > 1.0, \
        "the lap was not measured against the PB's clock"
    assert set(row["band"]) != {0}, "the map is neutral everywhere: nothing was compared"
    said = f"lap 3: {row['total_s']:.3f} s behind the PB at the line"
    assert said in page, said


def test_the_page_script_says_the_same_before_and_after_a_click(client, pair) -> None:
    """The script's own words, executed: the heading and the sentence it writes, not just the HTML."""
    quickjs = pytest.importorskip("quickjs")
    base, slow, quick = pair
    page = client.get(f"/session/{slow.name}?tab=lines&laps=3&withpb=1").text
    context, _drawn = _draw(page)
    assert context.eval("__byId['gainhead'].textContent") == \
        "Time gained and lost \u2014 lap 3 against the PB"
    totals = context.eval("__byId['gainlaptotals'].textContent")
    row = _payload(page, "GAIN")["laps"][0]
    assert totals == f"lap 3: {row['total_s']:.3f} s behind the PB at the line", totals
    # the hover box names the same reference, so a cursor on the map cannot say "lap 3 so far":
    # one name in the shipped script, used by the sentence, the heading and the hover readout
    from core.serve_tabs import _gain_script

    script = _gain_script()
    assert script.count("REF_NAME()") >= 3, "a readout still prints the reference's raw number"
    assert "' so far'" in script and "REF_NAME() + ' so far'" in script
    # the map itself: real colours on a real comparison, not the neutral grey of a lap against itself
    strokes = {node["stroke"] for node in _drawn if node["tag"] == "path"}
    assert len(strokes) >= 2, f"the map drew one colour only: {strokes}"


# ------------------------------------------------------------------- the drive with laps of its own
def test_a_drive_with_a_lap_of_its_own_keeps_its_own_reference(tmp_path, monkeypatch) -> None:
    """The PB is ticked but this drive has two laps: the map is still measured against lap 2."""
    from fastapi.testclient import TestClient

    base = tmp_path / "sessions"
    base.mkdir()
    slow = write_session(base, RING, laps=3, spin_lap=3, hz=20.0)
    _retime(slow, "2026-11-29T15:47:00Z")
    slow = slow.rename(base / "2026-11-29_1547_ams2_nurburgring-2020_formula-hitech-gen1-model3")
    manage.delete_laps(slow, [1])                     # laps 2 and 3 left, 3 the spun one
    quick = write_session(base, RING, laps=2, hz=20.0)
    _retime(quick, "2026-11-29T19:55:00Z")
    _ready(monkeypatch, base)
    pb = _pb(slow)
    assert pb is not None and Path(pb.folder) != slow
    report = serve.analysis_report(slow.name)
    reference = int(report["reference_lap"])
    assert reference in (2, 3), report["reference_lap"]
    page = TestClient(serve.app).get(f"/session/{slow.name}?tab=lines&laps=2,3&withpb=1").text
    assert _heading(page) == f"Time gained and lost — lap 3 against lap {reference}", _heading(page)
    gain = _payload(page, "GAIN")
    assert "reference_name" not in gain, "the drive's own reference was renamed as the PB"
    assert [row["number"] for row in gain["laps"]] == [2, 3]
    assert "against the PB" not in _panel(page), "the panel claims a comparison it did not make"


def test_a_drive_without_the_pb_ticked_is_untouched(client, pair) -> None:
    """No PB on the page, one lap of its own: the old sentence, word for word (nothing else moved)."""
    base, slow, quick = pair
    page = client.get(f"/session/{slow.name}?tab=lines&laps=3").text
    assert _heading(page) == "Time gained and lost — lap 3 against lap 3", _heading(page)
    assert "reference_name" not in _payload(page, "GAIN")
    assert "lap 3 is the reference: there is nothing to compare it with" in page


def test_a_copy_without_xz_gets_the_strip_measured_against_the_pb(tmp_path, monkeypatch, pair) -> None:
    """B7: a recording with no positions still draws the strip — against the PB, and saying so."""
    import csv
    import shutil

    from fastapi.testclient import TestClient

    base, slow, quick = pair
    bare = Path(shutil.copytree(slow, base / "2026-11-29_1604_ams2_test-ring_f-hit-g1-strip"))
    _retime(bare, "2026-11-29T16:04:00Z")            # a drive of its own, not a copy of the 15:47 one
    for path in (bare / "laps").glob("lap_*.csv"):
        rows = list(csv.reader(path.open(encoding="utf-8", newline="")))
        drop = [index for index, name in enumerate(rows[0]) if name in ("x_m", "z_m")]
        with path.open("w", encoding="utf-8", newline="") as handle:
            for row in rows:
                handle.write(",".join(cell for index, cell in enumerate(row)
                                      if index not in drop) + "\n")
    _clear()
    page = TestClient(serve.app).get(f"/session/{bare.name}?tab=lines&laps=3&withpb=1").text
    assert "No x/z positions" in page and "id='lineview'" not in page
    assert _heading(page) == "Time gained and lost — lap 3 against the PB", _heading(page)
    gain = _payload(page, "GAIN")
    assert gain["strip"] is True and gain.get("reference_name") == "the PB"
    assert gain["laps"] and gain["laps"][0]["total_s"] not in (None, 0)


# ------------------------------------------------------------------------------- the real drive
def test_the_real_nordschleife_drive_names_the_pb_when_it_has_one_lap_ticked(monkeypatch) -> None:
    """The rig's own 11:34 drive, one of its two laps ticked and the PB from the 16:03 drive."""
    from fastapi.testclient import TestClient

    if not here(NORDSCHLEIFE):
        pytest.skip("the 11:34 Nordschleife drive is in neither sessions/ nor .scratch/ here")
    _ready(monkeypatch, NORDSCHLEIFE.parent)
    pb = _pb(NORDSCHLEIFE)
    if pb is None or Path(pb.folder) == NORDSCHLEIFE:
        pytest.skip("no other Nordschleife drive to take the PB from on this machine")
    report = serve.analysis_report(NORDSCHLEIFE.name)
    reference = int(report["reference_lap"])
    page = TestClient(serve.app).get(
        f"/session/{NORDSCHLEIFE.name}?tab=lines&laps={reference}&withpb=1").text
    assert _heading(page) == f"Time gained and lost — lap {reference} against the PB", _heading(page)
    gain = _payload(page, "GAIN")
    assert gain.get("reference_name") == "the PB" and gain["reference"] == pb.lap
    row = gain["laps"][0]
    assert row["total_s"] == pytest.approx(float(report["laps"][reference - 1]["time_s"])
                                           - float(pb.time_s), abs=0.05)
    # the same page with its own two laps ticked and the PB ticked keeps its own reference
    plain = TestClient(serve.app).get(
        f"/session/{NORDSCHLEIFE.name}?tab=lines&laps={reference}&withpb=0").text
    assert "against the PB" not in _heading(plain), _heading(plain)
    assert "reference_name" not in _payload(plain, "GAIN")
