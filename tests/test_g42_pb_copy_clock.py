"""G42 — on a copy of the record's drive, every lap is priced on **this** window's clock.

The rig, 2026-12-02 (§Findings F1): the Sebring drive was recorded twice, natively (`…1245…-3`) and
through SimHub (`…1245…-2`), and the all-time best is the native lap 8 at 2:11.493 — the same
physical lap the SimHub window timed 2:10.880. v0.3.18 made the copy's **lap 8** read `PB 2:11.493`
(G40 (a)), but **lap 9** of the copy still read `vs best +0.426`, `vs all-time best -0.187 PB`: a lap
that beat the record, while the record's own copy of that lap is 132.525, +1.032. The cause was
`analysis.pbcompare.pb_gaps` measuring every lap except the PB's own against the **record's** clock, so
the ~0.6 s between the two windows of one afternoon was paid to the driver as a gain on every lap.

The rule this file pins (the rig left the method to us, and this is the rig's own option (a)):

* on a copy of the PB's drive, each lap's gap is this window's rows against **this window's own
  recording of the PB lap** — 130.880 here, which gives lap 9 +0.426 (the number the page already
  prints beside "vs best", so the two columns keep subtracting on one clock);
* the PB's own lap keeps naming the **record's** clock (`PB 2:11.493`), because that lap *is* the
  record (G40 (a)), and the record's own page is not touched at all (`+0.000 PB`);
* a lap that is quicker than the PB **on both windows** still reads as a gain and wears the mark;
* a "gain" that exists only on the copy's clock — this window timed the lap 1.5 s shorter than the
  record did — is **withheld** with the reason, because the rig's rule is that no lap may read as
  beating the PB unless it does on the record's own copy;
* `pb_time_went` (the corner comparison, printed by the Graphs waterfall and the Report's PB switch)
  follows the same rule: on a copy, the corners and the total are measured against this window's own
  PB lap, so its total is the Report's cell for that lap and not that number plus the windows' drift.

The rig's clocks are built here on a synthetic drive to its shape (the Sebring and 15:47 drives are
not in the repository), and the rule is then read off the real Imola native + SimHub pair the
repository does carry (`tests/real_drives.py`), skipped with a reason where a drive is absent.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from html import escape
from pathlib import Path
from typing import Sequence

import pytest
from real_drives import drive, needs

from analysis import pbcompare
from analysis.report import build_report
from core import serve, session as sessions
from ingest.synthetic import SyntheticTrack, write_session
from laps import pb

RING = SyntheticTrack("Test Ring", "GP", 4_300.0, 2, corners=8, corner_radius_m=20.0)

DRY = {"label": "dry", "temp_band": "cold"}
UNKNOWN = {"label": "unknown"}

#: The rig's clocks (FIX-LIST-13, G42), lap by lap. Lap 8 is the all-time best: 131.493 natively and
#: 130.880 through SimHub — one physical lap, 0.613 s apart. Lap 9 is the lap the rig read as a gain:
#: 132.525 on the record (+1.032), 131.306 on the copy, which is `vs best +0.426` (its own lap 8) and
#: `vs all-time best -0.187 PB` (the record's 131.493). The other laps are ordinary laps, each window
#: running ~0.6 s quicker than the other.
NATIVE_TIMES = (134.500, 133.200, 132.900, 133.500, 132.600, 132.400, 133.000, 131.493, 132.525)
SIMHUB_TIMES = (133.887, 132.587, 132.287, 132.887, 131.987, 131.787, 132.387, 130.880, 131.306)

#: A lap quicker than the PB **on both windows** but invalid (track limits), so it can never be the
#: PB and still keeps its gap: 130.900 on the record (-0.593), 130.400 on the copy (-0.480 there).
BEATING_NATIVE = 130.900
BEATING_SIMHUB = 130.400
#: A lap quicker than the PB only on the copy's clock: the record times it 132.000 (+0.507), while
#: this window's rows run 1.5 s shorter than the record's (130.500, a -0.380 "gain").
COPY_ONLY_NATIVE = 132.000
COPY_ONLY_SIMHUB = 130.500

#: The review's own three-lap shape (2026-12-02), which is the smallest form of the withheld case:
#: native (133.000, 131.493, 132.000), SimHub copy (132.400, 130.880, 130.500). The copy's lap 3 is
#: quicker than its own recording of the PB lap (-0.380) while the record times the same lap 0.507 s
#: behind the PB — so the Report must print no gain, and the Graphs waterfall may not print one either.
JUDGE_NATIVE = (133.000, 131.493, 132.000)
JUDGE_SIMHUB = (132.400, 130.880, 130.500)

#: The real pair the repository carries: the same Imola drive natively and through SimHub.
IMOLA_NATIVE = drive("2026-11-30_0014_ams2_imolaams2_formula-hitech-gen1-model3-3")
IMOLA_SIMHUB = drive("2026-11-30_0014_ams2_imolaams2_formula-hitech-gen1-model3-2")


# ------------------------------------------------------------------------------------------ fixtures
def _annotate(folder: Path, *, conditions: dict | None = None, date_utc: str | None = None,
              source: str | None = None, invalid: Sequence[int] = ()) -> Path:
    """Give a synthetic folder its conditions, date, source and the laps it lost to track limits."""
    meta = json.loads((folder / "session.json").read_text(encoding="utf-8"))
    if conditions is not None:
        for lap in meta["laps"]:
            lap["conditions"] = dict(conditions)
    if date_utc:
        meta["date_utc"] = date_utc
    if source:
        meta["source"] = source
    for number in invalid:
        for lap in meta["laps"]:
            if int(lap.get("number") or 0) == int(number):
                lap["valid"] = False
                lap["reason"] = "track_limits"
    (folder / "session.json").write_text(json.dumps(meta), encoding="utf-8")
    return folder


def _pace(folder: Path, times: Sequence[float]) -> Path:
    """Give every lap of a synthetic folder its own **rows'** clock — the rig's lap times.

    The Report measures a gap on the rows (`driven_s`), not on `session.json`'s claim, so a test that
    wants the rig's "0.613 s apart" has to move the rows: each lap file is scaled on its own, and the
    folder's claim, its `raw.csv.gz` and its lap entries are moved with it.
    """
    import csv
    import gzip

    meta = json.loads((folder / "session.json").read_text(encoding="utf-8"))
    raw_rows: list[dict] = []
    for path in sorted((folder / "laps").glob("lap_*.csv")):
        number = int(path.stem.split("_")[1])
        with path.open(encoding="utf-8") as handle:
            rows = list(csv.DictReader(handle))
        factor = float(times[number - 1]) / float(rows[-1]["t_s"])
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


def _later(date_utc: str, seconds: float) -> str:
    """`date_utc` moved `seconds` on, in the folder's own spelling — never a hard-coded clock."""
    moment = datetime.fromisoformat(str(date_utc).replace("Z", "+00:00"))
    return (moment + timedelta(seconds=seconds)).isoformat().replace("+00:00", "Z")


def _clear() -> None:
    """Every cache that could hold a stale answer for these folders."""
    from analysis import timeloss
    from laps.read import clear_cache
    clear_cache()
    timeloss.clear_caches()
    pb.forget()
    pbcompare.forget()


def _window(base: Path, times: Sequence[float], *, source: str, date_utc: str,
            conditions: dict | None = DRY, invalid: Sequence[int] = ()) -> Path:
    """One session folder of a drive, paced to `times` and recorded by `source` at `date_utc`."""
    folder = write_session(base, RING, laps=len(times), hz=20.0)
    _annotate(folder, conditions=conditions, date_utc=date_utc, source=source, invalid=invalid)
    return _pace(folder, times)


def _pair(base: Path, *, native_times: Sequence[float], twin_times: Sequence[float],
          date_utc: str = "2026-11-30T12:45:00Z", twin_conditions: dict | None = UNKNOWN,
          native_invalid: Sequence[int] = ()) -> tuple[Path, Path]:
    """The rig's shape: one `native_ams2` folder and one `simhub` copy of the same afternoon."""
    native = _window(base, native_times, source="native_ams2", date_utc=date_utc,
                     invalid=native_invalid)
    twin = _window(base, twin_times, source="simhub", date_utc=_later(date_utc, 2.0),
                   conditions=twin_conditions)
    _clear()
    return native, twin


def _rig_shape(base: Path, *, extra: Sequence[tuple[float, float]] = (),
               native_invalid: Sequence[int] = ()) -> tuple[Path, Path]:
    """The Sebring pair of the rig, plus any `(native, simhub)` lap the test adds on both windows."""
    native_times = tuple(NATIVE_TIMES) + tuple(lap[0] for lap in extra)
    twin_times = tuple(SIMHUB_TIMES) + tuple(lap[1] for lap in extra)
    return _pair(base, native_times=native_times, twin_times=twin_times,
                 native_invalid=native_invalid)


def _judge_pair(base: Path) -> tuple[Path, Path]:
    """The review's three-lap pair — the withheld gain in its smallest form."""
    return _pair(base, native_times=JUDGE_NATIVE, twin_times=JUDGE_SIMHUB)


@pytest.fixture()
def client(tmp_path, monkeypatch):
    """A page client over an empty `sessions/` the test fills, with every cache dropped."""
    base = tmp_path / "sessions"
    base.mkdir()
    monkeypatch.setattr(serve, "SESSIONS_DIR", base)
    monkeypatch.setattr(serve, "_service", None)
    serve._REPORT_CACHE.clear()
    _clear()
    from fastapi.testclient import TestClient
    yield base, TestClient(serve.app)
    serve._REPORT_CACHE.clear()


def _cells(page: str, lap: int) -> list[str]:
    """The seven `<td>`s of one lap's row on the Report, in the page's own order."""
    marker = f"<a href='?lap={lap}'>{lap}</a>"
    assert marker in page, f"lap {lap} has no row on the Report"
    row = page.split(marker, 1)[1].split("</tr>", 1)[0]
    return row.split("<td>")[1:]


def _best(folder: Path, folders: Sequence[Path]) -> pb.PersonalBest:
    """The PB this drive holds, asked the way the page asks it — or a skip."""
    best = pb.personal_best(folder, folders=list(folders))
    if best is None:
        pytest.skip(f"{folder.name} holds no qualifying lap here")
    return best


def _driven(report: dict, number: int) -> float | None:
    """One lap's rows clock on a report, as the page reads it."""
    row = next((lap for lap in report.get("laps") or []
                if int(lap.get("number") or 0) == int(number)), None)
    return None if row is None or row.get("driven_s") is None else round(float(row["driven_s"]), 3)


# -------------------------------------------------------------- the copy's other laps, one clock
def test_the_copies_other_laps_are_priced_on_its_own_clock(client) -> None:
    """The rig's F1 itself: the copy's lap 9 may not read as a lap that beat the record.

    The rig read `vs best +0.426`, `vs all-time best -0.187 PB` on the SimHub copy. Measured against
    this window's own recording of the PB lap (130.880) lap 9 is **+0.426**: a gap, not a gain, and
    the same number the "vs best" column already prints for it.
    """
    base, http = client
    native, twin = _rig_shape(base)
    folders = sessions.list_session_folders(base)
    best = _best(native, folders)
    assert (best.folder, best.lap, best.time_s) == (native, 8, 131.493), \
        "the fixture is not the rig's shape: the native lap 8 is not the PB"

    page = http.get(f"/session/{twin.name}?tab=report").text
    assert "-0.187" not in page, "the copy still prints the rig's false gain on lap 9"
    cell = _cells(page, 9)[3]
    assert cell.startswith("+0.426"), f"lap 9 of the copy is not on the copy's own clock ({cell})"
    assert "pbmark" not in cell, f"lap 9 of the copy is marked as the all-time best ({cell})"
    # …and the PB's own lap on the copy still names the record's clock (G40 (a), untouched)
    pb_cell = _cells(page, 8)[3]
    assert "pbmark" in pb_cell and "2:11.493" in pb_cell, pb_cell

    gaps = pbcompare.pb_gaps(build_report(twin), best, folder=twin)
    assert gaps[9]["pb_gap_s"] == pytest.approx(0.426, abs=1e-3)
    assert gaps[9]["beats_pb"] is False
    assert gaps[9]["clock"] == "rows" and gaps[9]["clock_note"] == pbcompare.COPY_CLOCK_NOTE
    assert gaps[9]["pb_time_s"] == 130.880, "the copy's own recording of the PB lap is not the clock"
    # the PB's own entry is the record's, as v0.3.18 printed it
    assert gaps[8]["pb_copy"] is True and gaps[8]["pb_gap_s"] == 0.0
    assert gaps[8]["pb_time_s"] == 131.493


def test_the_two_columns_subtract_on_the_copy(client) -> None:
    """One clock: "vs all-time best" minus "vs best" is the same number on every row of the copy."""
    base, http = client
    native, twin = _rig_shape(base)
    best = _best(native, sessions.list_session_folders(base))
    report = build_report(twin)
    gaps = pbcompare.pb_gaps(report, best, folder=twin)
    deltas = {row["number"]: row.get("delta_s") for row in report.get("laps") or []}
    differences = {round(float(gaps[number]["pb_gap_s"]) - float(deltas[number]), 3)
                   for number in gaps
                   if gaps[number]["pb_gap_s"] is not None and deltas.get(number) is not None}
    assert differences, "no lap of the copy has both columns"
    assert len(differences) == 1, \
        f"the two columns are not on one clock: the difference is {sorted(differences)}"
    assert differences == {0.0}, "the copy's PB lap is its own reference lap, so the columns agree"


def test_the_record_page_is_the_page_it_was(client) -> None:
    """The record's own page: every gap is the record's rows against its own PB, as before.

    G42 changes only the copy. On the native window the clock is the one it always was — the PB lap's
    own rows — so each cell is `driven_s − 131.493` to the millisecond, and no cell carries the copy's
    clock note.
    """
    base, http = client
    native, _twin = _rig_shape(base)
    best = _best(native, sessions.list_session_folders(base))
    page = http.get(f"/session/{native.name}?tab=report").text
    report = build_report(native)
    for row in report.get("laps") or []:
        number = int(row["number"])
        driven, delta = row.get("driven_s"), row.get("delta_s")
        cell = _cells(page, number)[3]
        if driven is None or delta is None:
            continue
        expected = f"{float(driven) - 131.493:+.3f}"
        assert cell.startswith(expected), f"lap {number} of the record reads {cell}, not {expected}"
    assert pbcompare.COPY_CLOCK_NOTE not in page
    gaps = pbcompare.pb_gaps(report, best, folder=native)
    assert gaps[8]["pb_gap_s"] == 0.0 and gaps[8]["pb_copy"] is False
    assert gaps[8]["pb_time_s"] == 131.493
    assert not any(entry["clock_note"] for entry in gaps.values() if entry["pb_gap_s"] is not None)


def test_a_lap_quicker_on_both_windows_still_reads_as_a_gain(client) -> None:
    """The other half of the rule: a real gain is never taken away.

    A lap quicker than the PB on the record's own clock (-0.593) **and** on the copy's (-0.480) — it
    is invalid, which is why it is not the PB — keeps its negative gap and its mark on both pages.
    """
    base, http = client
    native, twin = _rig_shape(base, extra=[(BEATING_NATIVE, BEATING_SIMHUB)],
                              native_invalid=(10,))
    best = _best(native, sessions.list_session_folders(base))
    assert best.lap == 8, "the quicker lap must not be the PB for this test to mean anything"

    gaps = pbcompare.pb_gaps(build_report(twin), best, folder=twin)
    assert gaps[10]["pb_gap_s"] == pytest.approx(-0.480, abs=1e-3), gaps[10]
    assert gaps[10]["beats_pb"] is True
    assert gaps[10]["why"] is None
    page = http.get(f"/session/{twin.name}?tab=report").text
    cell = _cells(page, 10)[3]
    assert cell.startswith("-0.480") and "pbmark" in cell, f"the copy lost a real gain ({cell})"
    # the record's own page shows the same gain on its own clock
    record = pbcompare.pb_gaps(build_report(native), best, folder=native)
    assert record[10]["pb_gap_s"] == pytest.approx(-0.593, abs=1e-3)
    assert record[10]["beats_pb"] is True


def test_a_gain_only_this_windows_clock_shows_is_withheld(client) -> None:
    """The rig's rule: no lap reads as beating the PB unless it does on the record's own copy.

    This lap runs 1.5 s shorter in the SimHub window than in the native one (a window that stalls,
    jumps or simply samples differently — the real Imola pair does it on its second lap). Against the
    copy's own PB lap it would read -0.380; the record times the same lap +0.507 against the PB. The
    number is withheld with the reason, and the two numbers it refused to print are carried for the
    rig: `window_gap_s` and `record_gap_s`.
    """
    base, http = client
    native, twin = _rig_shape(base, extra=[(COPY_ONLY_NATIVE, COPY_ONLY_SIMHUB)])
    best = _best(native, sessions.list_session_folders(base))
    assert best.lap == 8

    gaps = pbcompare.pb_gaps(build_report(twin), best, folder=twin)
    entry = gaps[10]
    assert entry["pb_gap_s"] is None, f"a gain only this window shows was printed ({entry})"
    assert entry["beats_pb"] is False
    assert entry["withheld"] is True
    assert entry["why"] == pbcompare.COPY_BEAT_WHY
    assert entry["cell_note"] == pbcompare.COPY_BEAT_CELL
    assert entry["window_gap_s"] == pytest.approx(-0.380, abs=1e-3)
    assert entry["record_gap_s"] == pytest.approx(0.507, abs=1e-3)
    page = http.get(f"/session/{twin.name}?tab=report").text
    cell = _cells(page, 10)[3]
    assert cell.startswith("—"), f"the copy printed a number the record does not show ({cell})"
    # …and the dash says why: a driver may not be left to read it as an unreadable lap or an out-lap
    assert escape(pbcompare.COPY_BEAT_CELL) in cell, f"the withheld gain does not say why ({cell})"
    assert "-0.380" not in page
    # the record's own page keeps the lap's own number on its own clock, and a bare dash stays bare
    record = pbcompare.pb_gaps(build_report(native), best, folder=native)
    assert record[10]["pb_gap_s"] == pytest.approx(0.507, abs=1e-3)
    assert record[10]["beats_pb"] is False
    assert record[10]["withheld"] is False
    assert pbcompare.COPY_BEAT_CELL not in _cells(
        http.get(f"/session/{native.name}?tab=report").text, 10)[3]


def test_the_withheld_gain_is_named_in_the_judges_three_lap_shape(client) -> None:
    """The review's smallest form of the case: the cell says why, and it is not a bare dash.

    Native (133.000, 131.493, 132.000), SimHub copy (132.400, 130.880, 130.500) — the copy's lap 3
    reads -0.380 against its own recording of the PB lap while the record times it +0.507.
    """
    base, http = client
    native, twin = _judge_pair(base)
    best = _best(native, [native, twin])
    assert (best.folder, best.lap, best.time_s) == (native, 2, 131.493)
    page = http.get(f"/session/{twin.name}?tab=report").text
    cell = _cells(page, 3)[3]
    assert cell.startswith("—"), cell
    assert escape(pbcompare.COPY_BEAT_CELL) in cell, cell
    assert "pbmark" not in cell
    # the PB's own lap on the copy is untouched, and the record's page prints the +0.507
    assert "2:11.493" in _cells(page, 2)[3]
    assert _cells(http.get(f"/session/{native.name}?tab=report").text, 3)[3].startswith("+0.507")


def test_the_graphs_total_is_withheld_when_the_cell_is(tmp_path, monkeypatch) -> None:
    """One page may not contradict the other: the Graphs waterfall withholds the total too.

    The review (2026-12-02): with the Report printing `—`, `pb_time_went(...)["summary"]["total_s"]`
    was still -0.380, so the waterfall said the lap was 0.38 s quicker than the all-time best — the
    one statement G42 forbids. The total is now withheld with the reason, the corner rows (which are
    differences inside one lap) stay, and a gain the record confirms still prints its number.
    """
    from core import serve_tabs

    base = tmp_path / "sessions"
    base.mkdir()
    native, twin = _judge_pair(base)
    best = _best(native, [native, twin])
    report = build_report(twin)
    went = pbcompare.pb_time_went(report, best, folder=twin, lap=3)
    assert went["withheld"] is True
    assert went["summary"]["total_s"] is None, "the corner comparison still prints the withheld gain"
    assert went["total_note"] == pbcompare.COPY_BEAT_CELL
    assert went["rows"], "the corner rows are intra-lap differences and should still be measured"
    # …and the page's own path out of it: `graphs_body` builds this dict for the waterfall
    monkeypatch.setattr(serve_tabs, "_has_corners", lambda report, number: False)
    water = serve_tabs._waterfall_against_pb(report, best, twin, 3)
    assert water is not None and water["total_s"] is None and water["withheld"] is True
    page = serve_tabs._waterfall(report, 3, water)
    assert "is withheld" in page and escape(pbcompare.COPY_BEAT_CELL) in page, page
    assert "together" not in page, f"the waterfall still adds the corners up as a total ({page})"
    assert "the lap itself is" not in page


def test_a_confirmed_gain_keeps_its_total_on_the_graphs_page(tmp_path, monkeypatch) -> None:
    """The other side of the same branch: a gain on both windows still prints its -0.480 total."""
    from core import serve_tabs

    base = tmp_path / "sessions"
    base.mkdir()
    native, twin = _rig_shape(base, extra=[(BEATING_NATIVE, BEATING_SIMHUB)], native_invalid=(10,))
    best = _best(native, [native, twin])
    report = build_report(twin)
    went = pbcompare.pb_time_went(report, best, folder=twin, lap=10)
    assert went["withheld"] is False and went["total_note"] is None
    assert went["summary"]["total_s"] == pytest.approx(-0.480, abs=1e-3)
    monkeypatch.setattr(serve_tabs, "_has_corners", lambda report, number: False)
    water = serve_tabs._waterfall_against_pb(report, best, twin, 10)
    assert water is not None and water["total_s"] == pytest.approx(-0.480, abs=1e-3)
    page = serve_tabs._waterfall(report, 10, water)
    assert "the lap itself is -0.480 s" in page, page
    assert escape(pbcompare.COPY_BEAT_CELL) not in page


def test_a_copy_without_the_pb_lap_of_its_own_falls_back_and_says_so(client) -> None:
    """A deleted lap leaves the copy no clock of its own: the record's is used, and `clock_note` says.

    The rig deletes laps; a copy whose lap 8 file is gone still has its lap 8 *claimed* in
    `session.json`. Nothing may crash and nothing may be invented: the gaps of the other laps are the
    record's numbers again, and the note says why, so a reader is never told the two windows agreed.
    """
    base, http = client
    native, twin = _rig_shape(base)
    best = _best(native, sessions.list_session_folders(base))
    (twin / "laps" / "lap_008.csv").unlink()
    _clear()
    report = build_report(twin)
    gaps = pbcompare.pb_gaps(report, best, folder=twin)
    assert gaps[9]["clock"] == "rows" and gaps[9]["clock_note"] == pbcompare.COPY_NO_LAP_NOTE
    assert gaps[9]["pb_time_s"] == 131.493, "the record's clock is not the fallback it was"
    assert gaps[8]["pb_copy"] is True and gaps[8]["pb_time_s"] == 131.493
    page = http.get(f"/session/{twin.name}?tab=report").text
    # the lap has no rows any more, so its number is not a link — the cell still names the record
    assert "2:11.493" in page and "pbmark" in page, "the copy lost the PB's own clock"


def test_a_record_and_a_copy_are_not_one_when_the_record_is_late(client) -> None:
    """A SimHub folder with no native twin of the same afternoon is its own drive (nothing joined).

    The PB here is the native drive's own lap, and the SimHub folder was recorded six hours later: it
    is not a copy of that drive, so it keeps the plain cross-drive answer (the record's clock, no
    note). Only the two windows of **one** afternoon get the G42 rule.
    """
    base, http = client
    lone = _window(base, SIMHUB_TIMES, source="simhub", date_utc="2026-11-30T12:45:00Z")
    native = _window(base, NATIVE_TIMES, source="native_ams2", date_utc="2026-11-30T18:45:00Z")
    _clear()
    best = _best(native, [native])
    assert best.folder == native
    gaps = pbcompare.pb_gaps(build_report(lone), best, folder=lone)
    assert not any(entry["pb_copy"] for entry in gaps.values()), \
        "a SimHub drive recorded six hours later was taken for a copy of the record"
    assert gaps[8]["clock_note"] is None
    assert gaps[9]["pb_gap_s"] == pytest.approx(131.306 - 131.493, abs=1e-3)


# ----------------------------------------------------------- the corner comparison follows the clock
def test_the_corner_total_on_the_copy_is_the_reports_cell(client) -> None:
    """`pb_time_went` on a copy: measured against this window's own PB lap, so the totals agree.

    The Graphs waterfall prints the total as "the lap itself is +x s". On a copy that number used to
    be the Report's cell **plus** the difference between the two windows' clocks; now it is the same
    number, measured against the same lap, and `pb_trace_from` says which recording was used.
    """
    base, http = client
    native, twin = _rig_shape(base)
    best = _best(native, sessions.list_session_folders(base))
    report = build_report(twin)
    gaps = pbcompare.pb_gaps(report, best, folder=twin)
    went = pbcompare.pb_time_went(report, best, folder=twin, lap=9)
    assert went["pb_trace_from"] == "this window", went["pb_trace_from"]
    assert went["rows"], went["note"]
    assert went["summary"]["total_s"] == pytest.approx(gaps[9]["pb_gap_s"], abs=1e-3), \
        "the corner comparison and the gap column are on two clocks"
    assert went["clock_note"] == pbcompare.COPY_CLOCK_NOTE
    # the record's own drive reads the record's trace, as it always did
    record_report = build_report(native)
    record_gaps = pbcompare.pb_gaps(record_report, best, folder=native)
    record = pbcompare.pb_time_went(record_report, best, folder=native, lap=9)
    assert record["pb_trace_from"] == "the record"
    assert record["clock_note"] is None
    if record_gaps[9]["pb_gap_s"] is not None:
        assert record["summary"]["total_s"] == pytest.approx(record_gaps[9]["pb_gap_s"], abs=2e-2)


# ------------------------------------------------------------------------------------ the real pair
@needs(IMOLA_NATIVE, "the 2026-11-30 00:14 Imola native drive")
@needs(IMOLA_SIMHUB, "the SimHub copy of that Imola drive")
def test_the_real_imola_copy_is_priced_on_its_own_clock() -> None:
    """The real pair, lap by lap: every gap of the copy is the copy's rows minus the copy's PB lap.

    The two windows agree to about 30 ms on the laps that matter (0.003 s on the PB's own lap), so
    the numbers barely move here — which is exactly the point of running it on the real recording:
    the rule may not move a number on a drive whose windows happen to agree, and it must still hold
    the one relation the page promises, `pb_gap_s = driven_s − <this window's PB lap>`.
    """
    pair = [folder for folder in (IMOLA_NATIVE, IMOLA_SIMHUB) if folder.is_dir()]
    if len(pair) != 2:
        pytest.skip("this machine has only one copy of the Imola drive")
    pb.forget()
    pbcompare.forget()
    best = _best(IMOLA_NATIVE, pair)
    assert best.folder == IMOLA_NATIVE, "the PB is not the native copy's lap"
    twin_report = build_report(IMOLA_SIMHUB)
    native_report = build_report(IMOLA_NATIVE)
    gaps = pbcompare.pb_gaps(twin_report, best, folder=IMOLA_SIMHUB)
    own_clock = _driven(twin_report, best.lap)
    assert own_clock is not None, "the copy has no rows for the PB's lap"
    for number, entry in gaps.items():
        if entry["pb_copy"]:
            assert entry["pb_time_s"] == round(float(best.time_s), 3)
            continue
        driven = _driven(twin_report, number)
        if entry["pb_gap_s"] is None or driven is None:
            continue
        assert entry["pb_gap_s"] == pytest.approx(round(driven - own_clock, 3), abs=1e-6), \
            f"lap {number} of the copy is not measured against the copy's own PB lap"
        assert entry["pb_time_s"] == own_clock
    # no lap of the copy reads as a gain the record does not show
    record_gaps = pbcompare.pb_gaps(native_report, best, folder=IMOLA_NATIVE)
    for number, entry in gaps.items():
        if entry["beats_pb"]:
            assert record_gaps[number]["beats_pb"], \
                f"lap {number} beats the PB on the copy but not on the record"
    # …and the corner comparison of the copy is measured inside the copy's own window
    went = pbcompare.pb_time_went(twin_report, best, folder=IMOLA_SIMHUB,
                                  lap=twin_report.get("reference_lap"))
    if went.get("rows"):
        assert went["pb_trace_from"] == "this window", went["pb_trace_from"]
        assert went["summary"]["total_s"] == pytest.approx(
            gaps[twin_report["reference_lap"]]["pb_gap_s"], abs=5e-2)
