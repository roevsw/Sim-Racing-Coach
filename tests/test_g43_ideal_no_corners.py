"""G43 — the ideal lap is printed on the Report even when the chosen lap has no corner table.

The v0.3.18 rig check (2026-12-02, F2) carried the driver's decision: **show it.** The Report's
"Where the time went" section returned before `_ideal_line` on four different paths, so a drive
whose chosen lap has no corner comparison showed no ideal lap at all:

* the drive has no timed lap to compare — a one-lap drive (the rig's 15:47), or one whose only other
  laps are invalid: the 19:01 Nordschleife drive in the repository reads "No timed lap to compare
  against the best yet.";
* the chosen lap's file cannot be read — `lap N could not be read`;
* the chosen lap is an out- or in-lap, which the report does not compare corner by corner (its note
  is printed instead of the table);
* the chosen lap is the reference itself, or any lap the corner detector found nothing on —
  "No corner analysis for this lap."

The ideal lap is what the drive's own best 200 m sectors add up to (`analysis.theory`): a fact about
the **drive**, not about the lap under the table. So every one of those pages now ends with the same
`<p class='ideal muted'>` paragraph that the page with the corner table prints under the three
ranked corners — and that page, the one with the table, is the page v0.3.18 printed: only *where*
the line is measured moved, not what it says or where it sits. The table's own test here renders the
page with the line and the same page without it and demands that the only difference is that
paragraph.

Nothing is added to the Lines or Graphs tabs: they carry no ideal line in v0.3.18 and this item does
not put one there (the page layout is the driver's call, asked separately).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from real_drives import drive, needs, pinned, require

from analysis import series, theory
from analysis.report import build_report
from core import serve
from core.contract import CANONICAL_COLUMNS, Frame, SessionMeta
from ingest.recorder import Recorder
from ingest.synthetic import SyntheticTrack, simulate
from laps import pb
from laps.read import clear_cache

RING = SyntheticTrack("Test Ring", "GP", 4_300.0, 2, corners=8, corner_radius_m=20.0)
DRY = {"label": "dry", "temp_band": "cold"}

IDEAL = "<p class='ideal muted'>"

NORDSCHEIFE_1901 = drive("2026-11-29_1901_ams2_nurburgring-2020_formula-hitech-gen1-model3")
IMOLA_NATIVE = drive("2026-11-30_0014_ams2_imolaams2_formula-hitech-gen1-model3-3")


# ---------------------------------------------------------------------------------------- fixtures
@pytest.fixture(autouse=True)
def fresh(tmp_path_factory):
    """Every test adds up its own grids in its own folder, and every cache is forgotten after it."""
    theory.set_store_directory(tmp_path_factory.mktemp("grids"))
    _forget()
    yield
    theory.forget()
    theory.set_store_directory(None)
    _forget()


def _forget() -> None:
    """Every cache that could hold a page or a grid: one drive is written between two renders."""
    clear_cache()
    pb.forget()
    series.clear_cache()
    theory.forget()
    serve._REPORT_CACHE.clear()
    serve._service = None


@pytest.fixture()
def base(tmp_path, monkeypatch) -> Path:
    """A sessions folder of this test's own — the folder the app serves (`SESSIONS_DIR`)."""
    root = tmp_path / "sessions"
    root.mkdir()
    monkeypatch.setattr(serve, "SESSIONS_DIR", root)
    return root


def _rows(laps: int = 2) -> list[dict]:
    """One drive's rows as `ingest.synthetic.simulate` builds them — known ground truth, real files."""
    return simulate(RING, laps=laps, hz=20.0)


def _write(base: Path, rows: list[dict], *, date_utc: str = "2026-01-01T10:00:00Z") -> Path:
    """Write the rows as a real session folder through the recorder, as `write_session` does."""
    meta = SessionMeta(track=RING.name, layout=RING.layout, car="F-HIT G1", car_class="F-HIT",
                       date_utc=date_utc, game="AMS2", source="synthetic", sample_hz=20.0,
                       track_length_m=RING.length_m)
    channels = {
        "game": "AMS2", "source": "synthetic", "sample_hz": 20.0, "distance_source": "synthetic",
        "channels": {name: True for name in CANONICAL_COLUMNS[1:]},
        "wheel_rps_unit": "rev_per_s_synthetic", "gravity_m_s2": 9.81,
        "steering_sign_applied": 1, "note": "synthetic fixture with known ground truth",
    }
    recorder = Recorder(Path(base), meta, channels)
    for row in rows:
        recorder.add(Frame(t_s=row["t_s"],
                           values={k: v for k, v in row.items() if k not in ("t_s", "lap")},
                           lap=row["lap"]))
    return recorder.close().root


def _drive(base: Path, *, laps: int = 2, date_utc: str = "2026-01-01T10:00:00Z") -> Path:
    """One synthetic drive, dry (so one condition key) and dated so it is the only one there."""
    folder = _write(base, _rows(laps), date_utc=date_utc)
    return _claims(folder, date_utc=date_utc, conditions=DRY)


def _claims(folder: Path, *, date_utc: str | None = None,
            conditions: dict | None = None) -> Path:
    """Change what `session.json` claims: the date a drive was driven, the conditions it was driven in.

    The conditions matter to the ideal lap — it adds up only laps in the drive's own condition keys
    (`theory.theoretical_best`'s default) — so every fixture here is one dry afternoon.
    """
    path = folder / "session.json"
    meta = json.loads(path.read_text(encoding="utf-8"))
    for lap in meta["laps"]:
        if conditions is not None:
            lap["conditions"] = dict(conditions)
    if date_utc:
        meta["date_utc"] = date_utc
    path.write_text(json.dumps(meta), encoding="utf-8")
    serve._REPORT_CACHE.clear()
    clear_cache()
    pb.forget()
    return folder


def _client():
    from fastapi.testclient import TestClient

    return TestClient(serve.app)


def _page(client, folder: Path, **query) -> str:
    params = "".join(f"&{name}={value}" for name, value in query.items())
    url = f"/session/{folder.name}?tab=report{params}"
    response = client.get(url)
    assert response.status_code == 200, (url, response.status_code)
    return response.text


def _ideal_paragraph(page: str) -> str:
    """The ideal-lap paragraph exactly as the page printed it, or "" when the page has none."""
    if IDEAL not in page:
        return ""
    rest = page.split(IDEAL, 1)[1]
    return IDEAL + rest.split("</p>", 1)[0] + "</p>"


# ------------------------------------------------------------------ the four pages without a table
def test_the_reference_laps_page_prints_the_ideal_lap(base) -> None:
    """`?lap=<reference>`: the lap compared with itself, so there is no corner analysis — and a line."""
    folder = _drive(base)
    reference = build_report(folder)["reference_lap"]
    assert reference is not None
    page = _page(_client(), folder, lap=reference)

    assert "No corner analysis for this lap." in page
    assert "<details><summary>every corner" not in page, "a lap with no corners grew a corner table"
    ideal = _ideal_paragraph(page)
    assert ideal.startswith(IDEAL + "your ideal lap"), ideal
    # last in the section: after the "no corner analysis" sentence, before the page's script
    assert page.index("No corner analysis for this lap.") < page.index(ideal)
    assert ideal + "<script>" in page, "the ideal lap is not the last thing the section says"
    assert page.count(IDEAL) == 1, "the ideal lap is printed twice"


def test_a_one_lap_drive_prints_the_ideal_lap(base) -> None:
    """The rig's 15:47 shape: the drive's only lap is its reference, so nothing is compared."""
    folder = _drive(base, laps=1)
    page = _page(_client(), folder)

    assert "No timed lap to compare against the best yet." in page
    ideal = _ideal_paragraph(page)
    assert ideal.startswith(IDEAL + "your ideal lap"), ideal
    assert ideal + "<script>" in page


def test_an_out_laps_page_keeps_its_note_and_prints_the_ideal_lap(base) -> None:
    """An out-lap is not compared corner by corner; its note is the section's last table-less word."""
    # a lap that starts a third of the way round, as an out-lap does: `start_mid_lap` in
    # `ingest.synthetic.FIXTURES` is the same shape, and the reader types it from its own rows
    rows = [row for row in _rows(2)
            if not (row["lap"] == 1 and row["lap_dist_m"] < 0.40 * RING.length_m)]
    folder = _claims(_write(base, rows), conditions=DRY)
    page = _page(_client(), folder, lap=1)

    assert "not compared corner by corner" in page
    ideal = _ideal_paragraph(page)
    assert ideal.startswith(IDEAL + "your ideal lap"), ideal
    assert page.index("not compared corner by corner") < page.index(ideal)
    assert ideal + "<script>" in page


def test_a_lap_that_could_not_be_read_still_prints_the_ideal_lap(base) -> None:
    """`lap N could not be read` is a page too: the drive's ideal lap does not depend on that file."""
    folder = _drive(base)
    client = _client()
    reference = build_report(folder)["reference_lap"]
    other = next(lap["number"] for lap in build_report(folder)["laps"]
                 if lap["number"] != reference)
    # the file that cannot be read: a lap file with no rows in it (the rig's 1604 folder carries
    # two-row files); the page names the file, not the reader's exception
    broken = folder / "laps" / f"lap_{int(other):03d}.csv"
    broken.write_text("", encoding="utf-8")
    serve._REPORT_CACHE.clear()
    clear_cache()
    page = _page(client, folder, lap=other)
    assert f"lap {other} could not be read" in page
    ideal = _ideal_paragraph(page)
    assert ideal.startswith(IDEAL + "your ideal lap"), ideal
    assert page.index("could not be read") < page.index(ideal)


# ------------------------------------------------------------- the page that does have the table
def test_the_page_with_the_corner_table_keeps_the_ideal_lap_where_it_always_has(base,
                                                                              monkeypatch) -> None:
    """The line stays under the three ranked corners, and nothing else on that page moves."""
    folder = _drive(base)
    page = _page(_client(), folder)
    assert "<details><summary>every corner on this lap" in page, "the fixture grew no corner table"
    ideal = _ideal_paragraph(page)
    assert ideal.startswith(IDEAL + "your ideal lap"), ideal
    assert "</ol>\n" + ideal + "\n<details>" in page, \
        "the ideal lap is not between the ranked corners and the full table, where G33 put it"

    # Take exactly that paragraph out and the page is the page a build that measures no ideal line
    # prints: one paragraph is the whole of this item's change to a page with corners.
    monkeypatch.setattr(serve, "_ideal_line", lambda folder: "")
    without = _page(_client(), folder)
    assert IDEAL not in without
    assert page.replace(ideal + "\n", "", 1) == without


def test_the_lines_and_graphs_tabs_still_carry_no_ideal_line(base) -> None:
    """The driver's layout: the ideal lap is the Report's, and this item does not add one elsewhere."""
    folder = _drive(base)
    client = _client()
    for tab in ("lines", "graphs"):
        page = client.get(f"/session/{folder.name}?tab={tab}")
        assert page.status_code == 200
        assert "class='ideal" not in page.text, f"the {tab} tab grew an ideal line"


# ------------------------------------------------------------------------------------ a real drive
@needs(NORDSCHEIFE_1901, "the 19:01 Nordschleife drive")
def test_the_real_19_01_drive_prints_its_ideal_lap_on_a_page_with_no_corner_table(monkeypatch) -> None:
    """The drive the repository carries: its Report says there is no timed lap to compare.

    Seven laps, of which one is an invalid timed lap, one the reference and the rest out- or in-laps,
    so the page the driver opens has no corner table at all (F2's shape, read off the code).
    """
    ok, why = pinned(NORDSCHEIFE_1901, laps=7)
    if not ok:
        pytest.skip(f"the 19:01 Nordschleife drive: {why}")
    folder = require(NORDSCHEIFE_1901, "the 19:01 Nordschleife drive")
    # the folder the app serves: `sessions/` on the rig, this drive's own copy here. The ideal sum
    # asks for nothing else — `analysis.theory` filters the pool on `laps.pb.identity`, so no other
    # track on the machine can enter this drive's number (G41).
    monkeypatch.setattr(serve, "SESSIONS_DIR", folder.parent)
    _forget()
    client = _client()

    default = _page(client, folder)
    # G53 (C), rig 2026-12-03: which of the two pages this is depends on the drive's answer, not on
    # this machine. The page prints "No timed lap to compare against the best yet." only when the
    # report holds no **valid timed** lap to inspect beside the reference — and on the rig the 19:01
    # window is a copy of the 16:03 drive, so its lap 5 takes the native window's answer (lap 15 of
    # the same physical lap, valid) and the page has its corner table. Both shapes are the one rule,
    # and the ideal lap must print on either: under the ranked corners when there is a table (the
    # Imola test below), on its own when there is not.
    report = build_report(folder)
    reference = report["reference_lap"]
    inspectable = [lap for lap in report["laps"]
                   if lap.get("type") == "timed" and lap.get("valid")
                   and lap.get("number") != reference]
    ideal = _ideal_paragraph(default)
    assert ideal.startswith(IDEAL + "your ideal lap"), ideal
    if inspectable:
        assert "No timed lap to compare against the best yet." not in default, (
            "the drive holds a valid timed lap to inspect, so the page may not say it has none")
    else:
        assert "No timed lap to compare against the best yet." in default
        assert "<details><summary>every corner" not in default
        # the sentence stands on its own on a page with no corner table: it never points at one
        assert "above" not in ideal and "these corners" not in ideal

    # and the same page through the one lap that never has corners, whatever else the drive holds
    reference = build_report(folder)["reference_lap"]
    assert reference is not None
    page = _page(client, folder, lap=reference)
    assert "No corner analysis for this lap." in page
    assert _ideal_paragraph(page).startswith(IDEAL + "your ideal lap")


@needs(IMOLA_NATIVE, "the native Imola drive")
def test_the_real_imola_page_keeps_its_ideal_lap_under_its_corner_table(monkeypatch) -> None:
    """A real drive whose chosen lap has corners: the line is where G33 put it, and printed once."""
    folder = require(IMOLA_NATIVE, "the native Imola drive")
    monkeypatch.setattr(serve, "SESSIONS_DIR", folder.parent)
    _forget()
    page = _page(_client(), folder)
    assert "<details><summary>every corner on this lap" in page
    ideal = _ideal_paragraph(page)
    assert ideal.startswith(IDEAL + "your ideal lap"), ideal
    assert "</ol>\n" + ideal + "\n<details>" in page
    assert page.count(IDEAL) == 1
