"""G40 (a) — the lap that *is* the all-time best reads as the PB on the other window of its drive.

The rig, 2026-12-02 (§Findings F2a): the Sebring drive was recorded twice, natively (`…1245…-3`) and
through SimHub (`…1245…-2`), and lap 8 is one physical lap. The native window timed it 2:11.493 and
that is the all-time best (`laps.pb.one_copy`, the native copy kept — G35 (a)). The SimHub Report
priced the same lap against itself and printed **"+0.000 -0.613 PB"**: the record lap, 0.6 s quicker
than the record. The driver's rule: *on a copy of the PB's drive the PB lap must read as the PB — the
native clock and the PB mark — not as a gain on itself*, and a lap that is not the PB keeps its gap.

`analysis.pbcompare._pb_drive` decides it, once, for the Report's table and for the corner rows: the
report's folder is a **non-native** window and the PB's folder is its **native** record of the same
afternoon (`laps.pb._same_drive`: one car/track/layout, `SAME_DRIVE_S` apart). The direction is
`one_copy`'s, so two *native* recordings of one track a minute apart — the rig's 21:21 and 21:22 Monza
drives — stay two drives; no lap of the second is a PB of the first.

The Report's cell then names the PB and its clock (`PB 2:11.493`) instead of a gap in either
direction, and the PB's own window still reads `+0.000 PB`, which the rig verified. Everything runs on
a folder pair built to the rig's shape and on the real Imola native + SimHub pair the repository has
(`tests/real_drives.py`), skipped with a reason where a drive is absent.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta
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

#: The rig's own clocks (FIX-LIST G40 (a)): Sebring lap 8, 2:11.493 natively and 2:10.880 through
#: SimHub — 0.613 s apart on one physical lap.
SEBRING_NATIVE = (133.900, 132.400, 131.493)
SEBRING_SIMHUB = (133.900, 132.400, 130.880)

#: The real pair the repository carries: the same Imola drive natively and through SimHub.
IMOLA_NATIVE = drive("2026-11-30_0014_ams2_imolaams2_formula-hitech-gen1-model3-3")
IMOLA_SIMHUB = drive("2026-11-30_0014_ams2_imolaams2_formula-hitech-gen1-model3-2")


# ------------------------------------------------------------------------------------------ fixtures
def _annotate(folder: Path, *, conditions: dict | None = None, date_utc: str | None = None,
              source: str | None = None) -> Path:
    """Give a synthetic folder the conditions, date and source this test wants."""
    meta = json.loads((folder / "session.json").read_text(encoding="utf-8"))
    if conditions is not None:
        for lap in meta["laps"]:
            lap["conditions"] = dict(conditions)
    if date_utc:
        meta["date_utc"] = date_utc
    if source:
        meta["source"] = source
    (folder / "session.json").write_text(json.dumps(meta), encoding="utf-8")
    return folder


def _pace(folder: Path, times: Sequence[float]) -> Path:
    """Give every lap of a synthetic folder its own **rows'** clock — the rig's lap times.

    The Report measures a gap on the rows (`driven_s`), not on `session.json`'s claim, so a test that
    wants the rig's real "0.613 s apart" has to move the rows. `write_session` writes every lap of a
    folder at the same pace, so unlike `tests/test_g35_pb_copies.py::_scale` this scales each lap on
    its own and the drive gets a fastest lap at all.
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
            conditions: dict | None = DRY) -> Path:
    """One session folder of a drive, paced to `times` and recorded by `source` at `date_utc`."""
    folder = write_session(base, RING, laps=len(times), hz=20.0)
    _annotate(folder, conditions=conditions, date_utc=date_utc, source=source)
    return _pace(folder, times)


def _pair(base: Path, *, native_times: Sequence[float], twin_times: Sequence[float],
          date_utc: str = "2026-11-30T12:45:00Z",
          twin_conditions: dict | None = UNKNOWN) -> tuple[Path, Path]:
    """The rig's shape: one `native_ams2` folder and one `simhub` copy of the same afternoon."""
    native = _window(base, native_times, source="native_ams2", date_utc=date_utc)
    twin = _window(base, twin_times, source="simhub", date_utc=_later(date_utc, 2.0),
                   conditions=twin_conditions)
    _clear()
    return native, twin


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


# ------------------------------------------- (a) the copy of the PB's drive reads the record lap
def test_the_copy_of_the_pb_drive_reads_the_pb_lap_as_the_pb(client) -> None:
    """The rig's own case: SimHub Sebring lap 8 read "-0.613 PB" for the lap the native copy holds.

    Built to the rig's clocks: native 2:11.493, SimHub 2:10.880 on one physical lap. The copy's PB
    lap must wear the mark and name the record's clock, and the number the rig read may not be on the
    page at all.
    """
    base, http = client
    native, twin = _pair(base, native_times=SEBRING_NATIVE, twin_times=SEBRING_SIMHUB)
    folders = sessions.list_session_folders(base)
    best = _best(native, folders)
    assert (best.folder, best.lap, best.time_s) == (native, 3, 131.493), \
        "the fixture is not the rig's shape: the native lap 8 is not the PB"

    page = http.get(f"/session/{twin.name}?tab=report").text
    cell = _cells(page, best.lap)[3]
    assert "pbmark" in cell, f"the PB lap of the copy is not marked as the PB ({cell})"
    assert "2:11.493" in cell, f"the copy does not name the record's clock ({cell})"
    assert "-0.613" not in page, "the copy still shows the record lap beating itself"
    # …and the data behind the cell says the same thing, on the drive's own folder
    gaps = pbcompare.pb_gaps(build_report(twin), best, folder=twin)
    assert gaps[best.lap]["is_pb"] is True and gaps[best.lap]["pb_copy"] is True
    assert gaps[best.lap]["pb_gap_s"] == 0.0 and gaps[best.lap]["beats_pb"] is False
    assert gaps[best.lap]["pb_time_s"] == 131.493, "the PB's own clock is not carried"


def test_the_pb_drives_own_window_is_unchanged(client) -> None:
    """The native Report is what the rig verified: its ★ lap reads "+0.000 PB", untouched."""
    base, http = client
    native, _twin = _pair(base, native_times=SEBRING_NATIVE, twin_times=SEBRING_SIMHUB)
    best = _best(native, sessions.list_session_folders(base))
    page = http.get(f"/session/{native.name}?tab=report").text
    cell = _cells(page, best.lap)[3]
    assert cell.startswith("+0.000"), cell
    assert "pbmark" in cell, "the drive's own ★ lap lost its PB mark"
    gaps = pbcompare.pb_gaps(build_report(native), best, folder=native)
    assert gaps[best.lap]["is_pb"] is True and gaps[best.lap]["pb_copy"] is False


def test_another_lap_of_the_copy_keeps_its_gap_to_the_pb(client) -> None:
    """The rig's second number — "lap 9 reads -0.187 PB" — stays a gap, on the copy's own clock.

    G42 (rig 2026-12-02): the copy's other laps are priced against **this window's own recording of
    the PB lap**, so the number here is the copy's lap minus the copy's lap 8 (132.400 − 130.880 =
    +1.520), not minus the record's 131.493 (+0.907, which handed the lap half a second it never
    drove). It is still a gap, it still carries no PB mark, and it is on the same clock as "vs best".
    """
    base, http = client
    native, twin = _pair(base, native_times=SEBRING_NATIVE, twin_times=SEBRING_SIMHUB)
    best = _best(native, sessions.list_session_folders(base))
    page = http.get(f"/session/{twin.name}?tab=report").text
    for lap in (1, 2):
        cell = _cells(page, lap)[3]
        assert cell.startswith("+") or cell.startswith("-"), f"lap {lap} lost its gap ({cell})"
        assert "pbmark" not in cell, f"lap {lap} was marked as the all-time best ({cell})"
    assert _cells(page, 2)[3].startswith("+1.520"), \
        "the copy's own lap is not measured against this window's own PB lap"


def test_two_native_drives_a_minute_apart_are_not_one_drive(client) -> None:
    """The rig's 21:21 and 21:22 Monza drives: two recordings, one track, 60 s apart — two drives.

    `laps.pb` pairs a native folder with a **copy** of it (`one_copy`), never two native recordings,
    and this answers the same way: the later drive's lap of the same number is not the PB of the
    earlier one, and it keeps its own gap.
    """
    base, http = client
    early = _window(base, (133.900, 132.400, 128.000), source="native_ams2",
                    date_utc="2026-11-29T21:21:00Z")
    late = _window(base, (139.900, 138.400, 137.493), source="native_ams2",
                   date_utc="2026-11-29T21:22:00Z")
    _clear()
    folders = sessions.list_session_folders(base)
    best = _best(late, folders)
    assert (best.folder, best.lap, best.time_s) == (early, 3, 128.0), \
        "the fixture is not the rig's shape: the earlier drive does not hold the PB"
    gaps = pbcompare.pb_gaps(build_report(late), best, folder=late)
    assert not any(entry["is_pb"] for entry in gaps.values()), \
        "a second native driving of one track was taken for a copy of the first"
    assert not any(entry["pb_copy"] for entry in gaps.values())
    assert gaps[best.lap]["pb_gap_s"] == pytest.approx(9.493, abs=0.01), \
        "the later drive's own lap 3 is not measured against the PB"
    # the page's own cell for that lap is a gap, not the record's clock (the header line above the
    # table — "PB 2:08.000, 29 Nov 21:21" — is the all-time best this drive is measured against)
    page = http.get(f"/session/{late.name}?tab=report").text
    cell = _cells(page, best.lap)[3]
    assert cell.startswith("+9.49"), cell
    assert "pbmark" not in cell, f"the later drive's lap was labelled the all-time best ({cell})"


def test_the_corner_rows_ask_the_same_question(tmp_path) -> None:
    """The corner rows and the table cannot disagree about which lap is the PB (one rule)."""
    base = tmp_path / "sessions"
    base.mkdir()
    native, twin = _pair(base, native_times=SEBRING_NATIVE, twin_times=SEBRING_SIMHUB)
    best = _best(native, [native, twin])
    on_the_copy = pbcompare.pb_time_went(build_report(twin), best, folder=twin, lap=best.lap)
    assert (on_the_copy["is_pb"], on_the_copy["pb_copy"]) == (True, True)
    on_the_record = pbcompare.pb_time_went(build_report(native), best, folder=native, lap=best.lap)
    assert (on_the_record["is_pb"], on_the_record["pb_copy"]) == (True, False)
    another = pbcompare.pb_time_went(build_report(twin), best, folder=twin, lap=2)
    assert (another["is_pb"], another["pb_copy"]) == (False, False)


# -------------------------------------------------------------------------------- the real pair
@needs(IMOLA_NATIVE, "the 2026-11-30 00:14 Imola native drive")
@needs(IMOLA_SIMHUB, "the SimHub copy of that Imola drive")
def test_the_real_imola_copy_reads_the_pb_lap_as_the_pb() -> None:
    """The real pair: the same drive natively and through SimHub, 15 s and 3 ms apart.

    The answer is taken from the drive as it is on this machine (G19): whichever lap it holds as the
    PB must read as the PB from both windows, and the copy must not price that lap against itself.
    """
    pair = [folder for folder in (IMOLA_NATIVE, IMOLA_SIMHUB) if folder.is_dir()]
    if len(pair) != 2:
        pytest.skip("this machine has only one copy of the Imola drive")
    pb.forget()
    best = _best(IMOLA_NATIVE, pair)
    assert best.folder == IMOLA_NATIVE, "the PB is not the native copy's lap"
    native_report, twin_report = build_report(IMOLA_NATIVE), build_report(IMOLA_SIMHUB)
    twin_gaps = pbcompare.pb_gaps(twin_report, best, folder=IMOLA_SIMHUB)
    entry = twin_gaps[best.lap]
    assert entry["is_pb"] is True and entry["pb_copy"] is True, "the copy does not hold the PB lap"
    assert entry["pb_gap_s"] == 0.0 and entry["beats_pb"] is False
    cell = serve._pb_gap_cell(entry)
    assert cell.startswith("<b class='pbmark'>PB</b> "), cell
    assert serve._clock(best.time_s) in cell, f"the record's clock is not named ({cell})"
    # the copy's own recording of that lap is a different clock, and it is not on the page as a gain
    twin_row = next(row for row in twin_report["laps"] if int(row.get("number") or 0) == best.lap)
    if twin_row.get("driven_s") is None or round(float(twin_row["driven_s"]), 3) == \
            round(float(best.time_s), 3):
        pytest.skip("this copy of the drive timed the lap identically, so there is no gain to show")
    assert f"{float(twin_row['driven_s']) - float(best.time_s):+.3f}" != "+0.000"
    assert f"{float(twin_row['driven_s']) - float(best.time_s):+.3f}" not in cell, \
        "the copy still prices the record lap against itself"
    # …and the native window is the reading the rig verified
    native_cell = serve._pb_gap_cell(pbcompare.pb_gaps(native_report, best, folder=IMOLA_NATIVE)[
        best.lap])
    assert native_cell.startswith("+0.000"), native_cell
