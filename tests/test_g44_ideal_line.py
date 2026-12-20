"""G44 — the ideal lap as **one more line** on the Lines tab, spliced from the sectors it is made of.

The driver's instruction (2026-12-02): *"Show it as one more line I can tick, like the PB. Give it its
own colour and leave it unticked when the page opens. … Build it only from native recordings, since
SimHub drives have no x/z. On a SimHub-only drive, say why there is no line and name the native drive
that has one, the way G35e does for the PB. If the ideal lap mixes sectors from different laps or
drives, join them into one line and mark where each sector starts. Hovering a sector should say which
lap and drive it came from. It must match the Report's ideal-lap sentence (G43): same sectors, same
time."*

What this module pins, and why each half needs a test:

* **the splice** — on a synthetic pair of native drives whose best sector times really do cross (one
  quick on the straights, one quick out of the corners), so the ideal lap is made of sectors from
  **two drives**: the line is one polyline from 0 m to the track length, no join point is drawn
  twice, every sector's start is a point of the line marked with the sector it begins, and each
  point's `x_m`/`z_m` are the *measured lap's own* positions, read back independently through
  `analysis.timeloss`;
* **the provenance** — the entry's `sectors` are the sectors `theoretical_best` returned: same
  numbers, stretches, times, laps, folders and source. The page's hover reads that list, so a second
  derivation in the script would be a second answer;
* **the Report's own number** — `time_s` and the legend's `ideal 1:42.013` are the very
  `ideal.time_s` the Report's sentence prints, from the Report's own call (`ideal_lap`, the same
  folder set and conditions as `core/serve._ideal_line`);
* **B7** — a sector measured in a SimHub copy is drawn from the native copy of that drive, by
  `laps.pb`'s rule; a SimHub-only drive gets G35e's sentence naming the drive that has a line, and no
  line; a sector whose drive has no native recording is a hole in the line, which G47 draws and
  names (`tests/test_g47_g48_ideal_gaps.py` — the rest of the line is drawn);
* **G35d** — an ideal lap that may not be quoted prints the Report's own reason and draws nothing;
* **nothing else moves** — a Lines page without `?withideal=1` is what it was (checked to the byte on
  the rig's own Monza drive by taking the ideal's own pieces back out of the flagged page), the
  ticked laps' payload and the replay's are untouched, and offering the line reads no lap file;
* **the page works** — the served scripts are executed in `quickjs` and a hover over the ideal line is
  dispatched, so the readout really names the sector, the lap and the drive; and the ideal's box
  counts towards the six places exactly as the PB's does.

The real drives are the rig's own, found the one way this project finds a drive
(`tests/real_drives.py`) and skipped with a reason when this machine does not have them: the 21:40
Monza drive (native, 29 sectors from 8 laps of it) and the 11:34 Nordschleife drive (its ideal lap is
made of sectors from **two** drives — 127 sectors from 6 laps).
"""

from __future__ import annotations

import html
import json
import math
import re
from pathlib import Path

import pytest
from real_drives import drive, needs, require

from analysis import charts, theory, timeloss, track_limits
from core import ideal_overlay as overlay
from core import serve
from core import session as sessions
from core.contract import CANONICAL_COLUMNS, Frame, SessionMeta
from ingest.recorder import Recorder
from ingest.synthetic import G, SyntheticTrack, simulate
from laps import pb as pb_mod
from laps.pb import _clock
from test_l14_page_scripts import _context

#: A short ring with eight known corners: 22 sectors of 200 m.
RING = SyntheticTrack("Test Ring", "GP", 4_300.0, 2, corners=8, corner_radius_m=20.0)

#: The two synthetic drives. Their speed profiles cross on purpose: `STRAIGHT` is quick on the
#: straights and slow to brake, `CORNER` is the other way round, so the best 200 m sector of the lap
#: belongs to one drive here and to the other there and the ideal lap is a splice of both. Measured on
#: this fixture: 19 sectors from one, 3 from the other.
STRAIGHT = dict(v_max_kmh=300.0, brake_g=0.35, accel_g=0.55, lat_g=1.45)
CORNER = dict(v_max_kmh=240.0, brake_g=1.15, accel_g=0.55, lat_g=1.45)

#: The rig's drives, wherever this machine keeps them.
MONZA = drive("2026-11-29_2140_ams2_monza_formula-hitech-gen1-model3-low-d")
NORDSCHLEIFE_1134 = drive("2026-11-29_1134_ams2_nurburgring-2020_formula-hitech-gen1-model3")
IMOLA_SIMHUB = drive("2026-11-30_0014_ams2_imolaams2_formula-hitech-gen1-model3-2")
NORDSCHLEIFE_1901 = drive("2026-11-29_1901_ams2_nurburgring-2020_formula-hitech-gen1-model3")


def _needs(folder: Path) -> pytest.MarkDecorator:
    """Skip a test that needs this drive when neither `sessions/` nor `.scratch/` has it."""
    return needs(folder, "the drive this test reads")


# ---------------------------------------------------------------------------------------- fixtures
def _write(base: Path, rows: list[dict], *, source: str = "native_ams2", date_utc: str,
           no_positions: bool = False) -> Path:
    """One session folder from simulated rows; `no_positions` writes the empty x/z a bridge has (B7)."""
    meta = SessionMeta(track=RING.name, layout=RING.layout, car="F-HIT G1", car_class="F-HIT",
                       date_utc=date_utc, game="AMS2", source=source, sample_hz=20.0,
                       track_length_m=RING.length_m)
    channels = {"game": "AMS2", "source": source, "sample_hz": 20.0,
                "distance_source": "synthetic",
                "channels": {name: True for name in CANONICAL_COLUMNS[1:]},
                "wheel_rps_unit": "rev_per_s_synthetic", "gravity_m_s2": G,
                "steering_sign_applied": 1, "note": "synthetic fixture"}
    recorder = Recorder(Path(base), meta, channels)
    for row in rows:
        values = {name: value for name, value in row.items() if name not in ("t_s", "lap")}
        if no_positions:
            values["x_m"] = None
            values["z_m"] = None
        recorder.add(Frame(t_s=row["t_s"], values=values, lap=row["lap"]))
    return recorder.close().root


def _conditions(folder: Path, **conditions: object) -> Path:
    """Give every lap of a synthetic folder the conditions this test wants (the contract's key)."""
    meta = json.loads((folder / "session.json").read_text(encoding="utf-8"))
    for lap in meta["laps"]:
        lap["conditions"] = dict(conditions)
    (folder / "session.json").write_text(json.dumps(meta), encoding="utf-8")
    return folder


def _clear() -> None:
    """Every cache that could hold a folder's answer, its report, its lap traces or its grid."""
    from laps.read import clear_cache

    clear_cache()
    pb_mod.forget()
    theory.forget()
    timeloss.clear_caches()
    serve._REPORT_CACHE.clear()


@pytest.fixture(autouse=True)
def fresh(tmp_path_factory):
    """The measured grids live in a folder of their own, so a test never answers from another's."""
    theory.set_store_directory(tmp_path_factory.mktemp("grids"))
    _clear()
    yield
    theory.forget()
    theory.set_store_directory(None)
    _clear()


@pytest.fixture()
def two_drives(tmp_path):
    """Two native drives of one car and track 2 h apart: straight-line quick against corner-quick."""
    base = tmp_path / "sessions"
    base.mkdir()
    corner = _write(base, simulate(RING, laps=1, hz=20.0, **CORNER),
                    date_utc="2026-12-01T10:00:00Z")
    straight = _write(base, simulate(RING, laps=1, hz=20.0, **STRAIGHT),
                      date_utc="2026-12-01T12:00:00Z")
    _conditions(corner, label="dry", temp_band="cold")
    _conditions(straight, label="dry", temp_band="cold")
    _clear()
    return base, corner, straight


@pytest.fixture()
def bridge(tmp_path):
    """One drive in two windows: the native one, and the bridge's copy — which has no x/z at all.

    Two laps each, so each window's own ideal lap may be quoted: a drive of one lap is `thin` in every
    sector and its sum is refused (G35d), which is a different test's subject.
    """
    base = tmp_path / "sessions"
    base.mkdir()
    native = _write(base, simulate(RING, laps=2, hz=20.0, **CORNER),
                    date_utc="2026-12-01T09:00:00Z")
    simhub = _write(base, simulate(RING, laps=2, hz=20.0, **CORNER), source="simhub",
                    date_utc="2026-12-01T09:00:15Z", no_positions=True)
    _conditions(native, label="dry", temp_band="cold")
    _conditions(simhub, label="dry", temp_band="cold")
    _clear()
    return base, native, simhub


@pytest.fixture()
def lonely(tmp_path):
    """One drive, one lap: every sector measured once, so the sum may not be quoted (G35d)."""
    base = tmp_path / "sessions"
    base.mkdir()
    folder = _write(base, simulate(RING, laps=1, hz=20.0, **CORNER),
                    date_utc="2026-12-01T08:00:00Z")
    _conditions(folder, label="dry", temp_band="cold")
    _clear()
    return base, folder


def _ideal(folder: Path, base: Path | None = None):
    """The Report's own answer for `folder`, asked the way the page asks it."""
    folders = sessions.list_session_folders(base if base is not None else folder.parent)
    return theory.theoretical_best(folder, folders=folders)


def _client(monkeypatch, base: Path):
    """A client on a sessions folder of this test's own (`core.serve.SESSIONS_DIR`, as the app has it)."""
    from fastapi.testclient import TestClient

    monkeypatch.setattr(serve, "SESSIONS_DIR", base)
    monkeypatch.setattr(serve, "_service", None)
    _clear()
    return TestClient(serve.app)


def _page(client, session_id: str, query: str = "tab=lines") -> str:
    """The page **as the browser ends up with it** — and since v0.3.30 that is two answers.

    The rig's 2026-12-07 check (item 4) took the ideal's build out of the page's own request: the
    page goes out with the laps and the ideal's row saying `building the ideal…`, and asks
    `GET /session/<id>/ideal` for the second half (`core.serve_tabs._ideal_fetch_js`), which it runs
    as it arrives. A reader that wants what the browser draws asks the same address with the same
    query, and appends it — the two halves together are byte for byte what the page used to carry
    inline, which is what every test in this file is about. The deferral itself is pinned by
    `tests/test_g54_ideal_deferred.py`.
    """
    response = client.get(f"/session/{session_id}?{query}")
    assert response.status_code == 200, f"{query} -> {response.status_code}"
    page = response.text
    if "fetch(url" in page:
        fragment = client.get(f"/session/{session_id}/ideal?{query}")
        if fragment.status_code == 200:
            page += fragment.text
    return page


def _payload(page: str, name: str = "LINES") -> dict:
    """The payload the page carries — and, since 2026-12-03, the entries it pushes after the page is drawn.

    The ideal lap's line is no longer inside `const LINES = {…}` (design §3 D, 2026-12-03: the click
    must not wait for it). It arrives as one more script, `LINES.laps.push({…})`, which the browser
    runs as it draws; a test reads the same two places the browser does, so what is asserted here is
    still the whole payload the map draws from.
    """
    found = re.search(rf"const {name} = (\{{.*?\}});</script>", page, re.S)
    payload = {} if found is None else json.loads(found.group(1))
    marker = f"{name}.laps.push("
    at = 0
    while True:
        index = page.find(marker, at)
        if index < 0:
            break
        value, consumed = json.JSONDecoder().raw_decode(page[index + len(marker):])
        payload.setdefault("laps", []).append(value)
        at = index + len(marker) + consumed
    return payload


def _entry(payload: dict) -> dict | None:
    return next((lap for lap in payload.get("laps") or [] if lap.get("ideal")), None)


def _without_the_ideal(page: str) -> str:
    """The flagged page with the ideal's own pieces taken back out: the page as it was without it."""
    text = re.sub(r"(name='withideal' value='1') checked", r"\1", page)
    # the tab links carry the switch, as the PB's do — an attribute, never the page's own script
    text = re.sub(r"(href='[^']*?)&withideal=1", r"\1", text)
    text = re.sub(r"<span class='legenditem ideallegend'.*?</span></span>", "", text, flags=re.S)
    # G48: the sentence that says what a dashed join means is the ideal's own — no other line on the
    # page has joins at all — so it leaves with the line (`idealjoin`, never the shared header)
    text = re.sub(r"<p class='muted idealjoin'>.*?</p>", "", text, flags=re.S)
    # 2026-12-03: the line itself is the page's second half — one `LINES.laps.push({…})` script — so taking
    # it back out is removing that script, and the payload that is left is the page's own.
    text = re.sub(r"<script>\(function \(\) \{\n  if \(typeof LINES.*?\)\(\);</script>", "",
                  text, flags=re.S)
    # v0.3.30: and the script that *asks* for the line is the ideal's own piece too — the page is
    # sent without the splice and fetches it (`core.serve_tabs._ideal_fetch_js`), so taking the ideal
    # back out means taking its fetch with it. Nothing else on the page carries `fetch(url`.
    text = re.sub(r"<script>\(function \(\) \{\n  var url = \"/session/.*?\}\)\(\);</script>", "",
                  text, flags=re.S)
    found = re.search(r"const LINES = (\{.*?\});</script>", text, re.S)
    assert found is not None, "the page carries no LINES payload"
    # 2026-12-03: what is left is the page's own payload — the ideal's entry was never in it (it is the
    # `laps.push` script that was just taken out), so nothing is dropped from `laps` here any more.
    return text


def _palette() -> tuple[str, ...]:
    """The map's own palette — the ideal's colour must not be one of them."""
    from core.serve_tabs import COLOURS

    return tuple(COLOURS)


# ------------------------------------------------------------------------------------ 1. the splice
def test_the_line_runs_from_zero_to_the_track_length(two_drives) -> None:
    """One polyline from the start line to the end of the track — not one line per sector.

    The ideal lap is made of sectors from **two** drives (that is what this fixture is for), so the
    join is the thing under test here: every point is one point, the distances strictly increase, and
    the last point is the last sector's own end — the length the drive declares.
    """
    base, corner, straight = two_drives
    ideal = _ideal(corner, base)
    assert ideal is not None and ideal.complete and ideal.trusted
    assert ideal.drives_considered == 2, "the fixture's two drives do not both win sectors"
    assert {sector.folder for sector in ideal.sectors} == {corner, straight}
    folders = sessions.list_session_folders(base)
    drawn = overlay.build_line(ideal, corner, folders=folders)
    assert drawn.added, drawn.reason
    entry = drawn.entry
    distances = entry["distance_m"]
    assert distances[0] == 0.0, "the line does not start on the start line"
    assert distances[-1] == pytest.approx(float(ideal.sectors[-1].to_m), abs=0.15), \
        "the line does not end where the last sector ends"
    assert distances[-1] == pytest.approx(entry["track_length_m"], abs=0.15)
    assert all(later > earlier for earlier, later in zip(distances, distances[1:])), \
        "a join point was drawn twice"
    assert len(distances) == len(entry["x_m"]) == len(entry["z_m"]) == len(entry["offset_m"])
    assert all(value is not None for value in entry["x_m"]), "the line has a hole in it"
    assert len(distances) >= len(ideal.sectors), "fewer points than sectors"


def test_every_sector_start_is_a_point_marked_with_the_sector_it_begins(two_drives) -> None:
    """G44: "join them into one line and mark where each sector starts".

    The start of a sector is a point of the line (not a value interpolated at draw time) and that
    point says which sector it begins — `point_sector`, plus a `sector` mark at the same distance for
    the tick the driver sees.
    """
    base, corner, straight = two_drives
    ideal = _ideal(corner, base)
    folders = sessions.list_session_folders(base)
    entry = overlay.build_line(ideal, corner, folders=folders).entry
    # A sector's tick is on its own edge: that is where its **time** changes, which is what the mark
    # says ("sector N starts at X m"). Where the drawn line changes lap is a different station and the
    # hover quotes it (`core.ideal_joins.switch`, G48's second decision of 2026-12-03).
    starts = {sector.sector: round(float(sector.from_m), 1) for sector in ideal.sectors}
    marks = entry["marks"]
    assert len(marks) == len(ideal.sectors)
    assert {mark["kind"] for mark in marks} == {overlay.SECTOR_MARK}
    assert [mark["label"] for mark in marks] == [f"sector {s.sector}" for s in ideal.sectors]
    for number, mark in zip(starts, marks):
        # the tick sits on the sector's own edge (the **time**'s boundary, which is what the mark
        # says). The page finds the nearest point of the line to put it on (`drawMarks`, 120 m), and
        # since G48's second decision that point can be the switch rather than the edge itself.
        nearest = min(range(len(entry["distance_m"])),
                      key=lambda i: abs(entry["distance_m"][i] - mark["d"]))
        assert abs(entry["distance_m"][nearest] - mark["d"]) <= 120.0, (
            f"sector {number}'s tick at {mark['d']} m is nowhere near a point of the line")
        assert entry["point_sector"][nearest] in (number, number - 1, number + 1), \
            f"the point nearest {mark['d']} m is filed under sector {entry['point_sector'][nearest]}"
    # the marks straddle the whole lap, not just its first corner
    assert marks[0]["d"] == 0.0
    assert marks[-1]["d"] == pytest.approx(round(float(ideal.sectors[-1].from_m), 1), abs=100.5)


def test_the_provenance_is_the_sectors_the_report_added_up(two_drives) -> None:
    """The entry's `sectors` are `theoretical_best`'s own: numbers, stretches, times, laps, folders.

    One answer for the page: the hover prints the sector, the lap and the drive from this list, so
    nothing in the script derives a second one.
    """
    base, corner, straight = two_drives
    ideal = _ideal(corner, base)
    folders = sessions.list_session_folders(base)
    entry = overlay.build_line(ideal, corner, folders=folders).entry
    assert len(entry["sectors"]) == len(ideal.sectors)
    for drawn, sector in zip(entry["sectors"], ideal.sectors):
        assert drawn["sector"] == sector.sector
        assert drawn["from_m"] == pytest.approx(sector.from_m)
        assert drawn["to_m"] == pytest.approx(sector.to_m)
        assert drawn["time_s"] == sector.time_s
        assert drawn["session_id"] == sector.session_id
        assert drawn["lap"] == sector.lap
        assert drawn["folder"] == str(sector.folder)
        assert drawn["folder_name"] == Path(sector.folder).name
        assert drawn["source"] == sector.source
        assert drawn["read_folder"] == str(sector.folder), \
            "a native sector was read from somewhere other than the folder it came from"
        assert drawn["from_native"] is False
    assert [item["sector"] for item in entry["sectors"]] == [s.sector for s in ideal.sectors], \
        "the sectors are not in the ideal lap's order"
    assert len({item["read_folder"] for item in entry["sectors"]}) == 2, \
        "the fixture's line does not splice two folders"


def test_the_points_are_the_lap_that_measured_them(two_drives) -> None:
    """Each stretch of the line is the measured lap's own positions, read back from its own rows.

    Not a rescaled or a smoothed line: at the sector's start and at its end, the drawn `x_m`/`z_m`
    are that folder's lap's own values at that distance (`LapTrace.at`, the interpolation every other
    chart uses), to the decimetre the Lines tab rounds to — **or** that same point pulled back inside
    the band of the drive that recorded it, which is G48's rule of 2026-12-03 ("whatever is drawn
    must stay within the track limits"). The clamp moves a point by decimetres and only where the
    band is a decimetre or two narrower than the lap's own line at that cell (`band_fixed`,
    `band_shift_m` in the payload); `overlay._drawn_point` is the one rule for it, and this asks it
    for the answer rather than allowing a slack.
    """
    base, corner, straight = two_drives
    ideal = _ideal(corner, base)
    folders = sessions.list_session_folders(base)
    entry = overlay.build_line(ideal, corner, folders=folders).entry
    checked = 0
    for drawn in entry["sectors"]:
        trace = next(item for item in timeloss.load_chart_laps(Path(drawn["read_folder"]),
                                                              [drawn["lap"]]).traces
                     if item.number == drawn["lap"])
        band = track_limits.band(Path(drawn["read_folder"]))
        inside = [index for index, distance in enumerate(entry["distance_m"])
                  if drawn["from_m"] - 1e-6 <= distance <= drawn["to_m"] + 1e-6
                  and entry["point_sector"][index] == drawn["sector"]]
        assert inside, f"sector {drawn['sector']} has no point of its own"
        for index in (inside[0], inside[-1]):
            distance = entry["distance_m"][index]
            measured = (round(trace.at("x_m", distance), 1), round(trace.at("z_m", distance), 1))
            assert (entry["x_m"][index], entry["z_m"][index]) == \
                overlay._drawn_point(band, distance, *measured), (
                    f"sector {drawn['sector']}'s point at {distance:.0f} m is neither the lap's own "
                    f"position {measured} nor that position inside its own band")
            checked += 1
    assert checked == 2 * len(ideal.sectors)


def test_the_offset_is_measured_in_this_drives_frame(two_drives) -> None:
    """`offset_m` is `charts._lateral` against **the drive on screen's** reference line.

    The ideal line is no lap of this drive, so its offsets cannot be its own drive's: the hover reads
    "1.2 m outside" against the line the driver is hovering over. Pinned by recomputing point by
    point with the same helper `charts.lines()` measures its own laps with.
    """
    base, corner, straight = two_drives
    ideal = _ideal(corner, base)
    folders = sessions.list_session_folders(base)
    entry = overlay.build_line(ideal, corner, folders=folders).entry
    assert entry["offset_from"] == str(corner)
    reference = timeloss.load_chart_laps(corner, []).reference
    grid = charts._grid(reference)
    ref_x = charts._channel_at(reference, "x_m", grid)
    ref_z = charts._channel_at(reference, "z_m", grid)
    heading = []
    for at in range(len(grid)):
        before, after = max(0, at - 1), min(len(grid) - 1, at + 1)
        heading.append(math.atan2((ref_z[after] or 0.0) - (ref_z[before] or 0.0),
                                  (ref_x[after] or 0.0) - (ref_x[before] or 0.0)))
    for index in (1, len(entry["distance_m"]) // 2, len(entry["distance_m"]) - 1):
        expected = round(charts._lateral(ref_x, ref_z, grid, heading, entry["distance_m"][index],
                                         entry["x_m"][index], entry["z_m"][index]), 2)
        # the drawn x/z are rounded to the decimetre, so the offset may differ by that much and no more
        assert entry["offset_m"][index] == pytest.approx(expected, abs=0.2)


def test_the_time_is_the_number_the_report_prints(two_drives, monkeypatch) -> None:
    """The legend's `ideal 1:42.013` and the Report's sentence are one number, from one call.

    `ideal_lap()` asks `theoretical_best(folder, folders=list_session_folders(SESSIONS_DIR))` — the
    Report's own call and folder set — so the time, the sectors and the sentence cannot drift apart.
    """
    base, corner, straight = two_drives
    folders = sessions.list_session_folders(base)
    ideal = _ideal(corner, base)
    entry = overlay.build_line(ideal, corner, folders=folders).entry
    assert entry["time_s"] == ideal.time_s
    assert entry["time_text"] == _clock(ideal.time_s)
    assert entry["label"] == f"ideal {_clock(ideal.time_s)}"
    assert overlay.ideal_label(ideal) == entry["label"]
    assert _clock(ideal.time_s) in ideal.sentence(), \
        "the Report's sentence does not print the time the line's legend prints"
    # …and the page's own call, on the app's own folder set, is that very answer
    monkeypatch.setattr(serve, "SESSIONS_DIR", base)
    same = overlay.ideal_lap(corner)
    assert same is not None and same.time_s == ideal.time_s
    assert [sector.as_dict() for sector in same.sectors] == \
        [sector.as_dict() for sector in ideal.sectors]
    assert same.sentence() == ideal.sentence()


# ------------------------------------------------------------------------------ 2. native only (B7)
def test_a_simhub_sector_is_drawn_from_its_native_twin(bridge) -> None:
    """B7: the bridge records no x/z, so that sector's line is the native copy's — `laps.pb`'s rule.

    The ideal here is the SimHub window's own (the pool is that one folder), so every sector names the
    SimHub folder — and every one of them is drawn from the native copy of the same drive, named in
    the entry (`read_folder`, `from_native`), with that copy's own positions.
    """
    base, native, simhub = bridge
    ideal = theory.theoretical_best(simhub, folders=[simhub])
    assert ideal is not None and ideal.sectors
    assert {sector.folder for sector in ideal.sectors} == {simhub}
    offered, reason = overlay.offer(ideal, native, folders=[simhub, native])
    assert offered is True and reason is None
    drawn = overlay.build_line(ideal, native, folders=[simhub, native])
    assert drawn.added, drawn.reason
    entry = drawn.entry
    assert entry["line_folders"] == [str(native)], "the line was not read from the native copy"
    assert all(item["from_native"] is True for item in entry["sectors"])
    assert all(item["read_folder"] == str(native) for item in entry["sectors"])
    assert all(item["folder"] == str(simhub) for item in entry["sectors"])
    trace = timeloss.load_chart_laps(native, [ideal.sectors[0].lap]).traces[0]
    assert entry["x_m"][0] == round(trace.at("x_m", entry["distance_m"][0]), 1)
    assert any(value is not None for value in entry["x_m"])


def test_a_simhub_only_drive_says_where_the_line_is_and_draws_none(bridge, monkeypatch) -> None:
    """G35e's words for the ideal lap: no x/z here, and here is the drive that has one."""
    base, native, simhub = bridge
    from core import serve as serve_module

    # asked for by itself, as when the two recordings are not one drive: otherwise the other one opens
    monkeypatch.setattr(serve_module, "_native_copy", lambda session_id: None)
    client = _client(monkeypatch, base)
    page = _page(client, simhub.name)
    assert "No x/z positions in this session" in page, "the page stopped saying why it has no line"
    assert re.search(r"The ideal lap — [0-9:.]+ — has a line in", page), \
        "the page does not say where the ideal lap's line is"
    assert native.name in page, "the page does not name the native drive that has a line"
    assert "recorded x/z" in page and "open that drive's Lines tab" in page
    assert "<label class='lapbox idealbox'>" not in page, "a line was offered on a drive without x/z"
    assert _entry(_payload(page)) is None


def test_the_address_answers_empty_without_reading_any_other_drive(bridge, monkeypatch) -> None:
    """RIG-STEPS step 6 and the rig's §6: **an empty answer costs this drive and no other folder**.

    The rig's 16:04 Nordschleife drive is a SimHub window whose ideal lap (7:20.678) has its line in
    the native 16:03 drive, so `/session/<id>/ideal` owes an empty answer — and took **2.36-2.51 s on
    every ask** to work that out. What it built first was the family's corpus (every drive of the
    pool, summarised) because the sentence that names the drive holding the line needs it. The answer
    does not: an ideal line is measured in the **drive on screen's own** frame, and a drive that
    recorded no x/z has none (`ideal_overlay.has_own_line`).

    So the address asks that first and the corpus is never read — measured here by counting the calls
    to `ideal_overlay._answers`, the one function that reads the family. The words are not lost: the
    *page* still asks for them and still prints them (the second half of this test), which is where
    the driver actually reads them.
    """
    from core import ideal_overlay
    from core import serve as serve_module

    base, native, simhub = bridge
    monkeypatch.setattr(serve_module, "SESSIONS_DIR", base)
    monkeypatch.setattr(serve_module, "_native_copy", lambda session_id: None)
    seen: list[int] = []
    real = ideal_overlay._answers

    def counting(folders):
        answer = real(folders)
        seen.append(len(answer))
        return answer

    monkeypatch.setattr(ideal_overlay, "_answers", counting)
    _clear()
    body = serve_module.session_ideal_fragment(simhub.name)
    assert body == "", f"a drive with no x/z of its own answered {len(body)} bytes"
    assert seen == [], f"the empty answer read {len(seen)} family corpus/corpora: {seen}"
    # ...and the page still says why, naming the drive that has the line: the sentence is the page's
    from core import serve_tabs

    plan = serve_tabs.ideal_plan(simhub)
    assert plan.ideal is not None and plan.open is False
    assert native.name in (plan.reason or ""), plan.reason
    assert seen and seen[0] > 1, "the page's sentence did not read the family, so it could not name it"
    # the page's own two halves agree with the address about whether there is a line
    assert "idealbox" not in _page(_client(monkeypatch, base), simhub.name)


def test_a_sector_with_no_native_recording_is_a_hole_and_the_rest_is_drawn(monkeypatch,
                                                                          tmp_path) -> None:
    """G47 (driver, 2026-12-02) **reversed** G44's answer here: the line is drawn, the hole is marked.

    The SimHub-only drive wins some sectors and no recording can draw those stretches. G44 refused the
    whole line for them ("a splice with a hole in it would…"); the driver's decision is the opposite —
    *"where a sector truly has no x/z, draw the rest of the ideal line and mark the gaps"* — so the
    line is offered, drawn over everything it has, and says which sectors it has not, without the
    hidden switch. What this test keeps from G44 is the naming: the drive that recorded no x/z is
    named, and the Report's time is not quietly shortened. `tests/test_g47_g48_ideal_gaps.py` is where
    the hole itself — the break, the absent points, the marks — is pinned.
    """
    base = tmp_path / "sessions"
    base.mkdir()
    native = _write(base, simulate(RING, laps=1, hz=20.0, **CORNER),
                    date_utc="2026-12-01T09:00:00Z")
    bridge_only = _write(base, simulate(RING, laps=1, hz=20.0, **STRAIGHT), source="simhub",
                         date_utc="2026-12-01T14:00:00Z", no_positions=True)
    for folder in (native, bridge_only):
        _conditions(folder, label="dry", temp_band="cold")
    _clear()
    folders = sessions.list_session_folders(base)
    ideal = theory.theoretical_best(native, folders=folders)
    assert ideal is not None
    assert any(sector.folder == bridge_only for sector in ideal.sectors), \
        "the fixture's SimHub-only drive won no sector, so this test proves nothing"
    offered, reason = overlay.offer(ideal, native, folders=folders)
    assert offered is True and reason is None, "the line with a hole in it is not offered"
    gap = overlay.gap_note(ideal, native, folders=folders)
    assert gap and bridge_only.name in gap, "the sentence does not name the drive that has no x/z"
    assert "x/z" in gap and _clock(ideal.time_s) in gap
    drawn = overlay.build_line(ideal, native, folders=folders)
    assert drawn.added and drawn.gaps and drawn.undrawn
    assert drawn.entry["sectors_drawn"] < len(ideal.sectors)
    client = _client(monkeypatch, base)
    page = _page(client, native.name, "tab=lines&withideal=1")
    assert "idealbox" in page, "a line that can be drawn with a hole in it was not offered"
    entry = _entry(_payload(page))
    assert entry is not None and entry["gaps"]
    assert bridge_only.name in page and "x/z" in page
    # the driver's complaint: the reason must not be reachable only by typing the switch...
    plain = _page(client, native.name)
    assert bridge_only.name in plain and "x/z" in plain
    assert _entry(_payload(plain)) is None
    assert "idealbox" in plain


def test_a_simhub_drive_names_the_folder_that_holds_the_ideals_line(monkeypatch, tmp_path) -> None:
    """G35e's words where the line is in **another** drive: "…has a line in <folder>, which recorded x/z".

    The review's pool: a SimHub-only drive asked for its Lines, over a corpus that also holds a native
    drive of the same car and track. The ideal lap's sectors are measured in both, and the ones
    measured in the native folder can be drawn — so the sentence must send the driver to that folder.
    Saying "no native recording of the same drive is on disk" would be false about the ideal lap: its
    line is in the native drive, one click away.
    """
    base = tmp_path / "sessions"
    base.mkdir()
    native = _write(base, simulate(RING, laps=1, hz=20.0, **CORNER),
                    date_utc="2026-12-01T09:00:00Z")
    bridge = _write(base, simulate(RING, laps=1, hz=20.0, **STRAIGHT), source="simhub",
                    date_utc="2026-12-01T14:00:00Z", no_positions=True)
    for folder in (native, bridge):
        _conditions(folder, label="dry", temp_band="cold")
    _clear()
    folders = sessions.list_session_folders(base)
    ideal = theory.theoretical_best(bridge, folders=folders)
    assert ideal is not None and ideal.trusted
    held = {Path(sector.folder).name for sector in ideal.sectors}
    assert native.name in held, "the fixture's native drive won no sector"
    assert bridge.name in held, "the fixture's SimHub drive won no sector, so the pool is not mixed"
    offered, reason = overlay.offer(ideal, bridge, folders=folders)
    assert offered is False and reason
    assert native.name in reason, "the sentence does not name the drive that has the ideal's line"
    assert "recorded x/z" in reason and "open that drive's Lines tab" in reason
    assert "no native recording" not in reason, \
        "it says the ideal lap has no line anywhere, though a native drive holds part of it"
    # …and the page the driver reads says the same
    client = _client(monkeypatch, base)
    page = _page(client, bridge.name)
    assert native.name in page, "the SimHub drive's page does not name the folder with the line"
    assert "recorded x/z" in page and "open that drive's Lines tab" in page
    assert _entry(_payload(page)) is None
    assert "idealbox" not in page


# -------------------------------------------------------------------------- 3. the untrusted ideal
def test_an_untrusted_ideal_prints_the_reports_reason_and_draws_nothing(lonely, monkeypatch) -> None:
    """G35d: a sum that may not be quoted has no number to put on a line — say the Report's reason."""
    base, folder = lonely
    ideal = _ideal(folder, base)
    assert ideal is not None and ideal.trusted is False
    assert "cannot be quoted" in ideal.sentence()
    client = _client(monkeypatch, base)
    page = _page(client, folder.name, "tab=lines&withideal=1")
    assert ideal.sentence() in page, "the page does not print the Report's own reason"
    assert "idealbox" not in page, "a line was offered for a sum that may not be quoted"
    assert _entry(_payload(page)) is None
    plain = _page(client, folder.name)
    assert ideal.sentence() not in plain, "the page says it without being asked"
    assert plain.count("legenditem") == page.count("legenditem")


# ------------------------------------------------------------------------ 4. nothing else moves
@_needs(MONZA)
def test_without_the_switch_the_page_is_what_it_was(monkeypatch) -> None:
    """No `?withideal=1`: no ideal line, no legend entry, and the drawing is byte for byte the same.

    The check takes the ideal's own three pieces back out of the flagged page — the `checked` on its
    box, its legend entry and its entry in the `LINES` payload — and asserts that what is left is
    exactly the page the tab serves without the switch. So the flag adds the ideal and moves nothing
    else: not the laps' payload, not the replay's, not the map's camera.
    """
    monza = require(MONZA, "the 28-lap Monza drive")
    client = _client(monkeypatch, monza.parent)
    plain = _page(client, monza.name)
    flagged = _page(client, monza.name, "tab=lines&withideal=1")
    assert plain != flagged, "the switch changed nothing at all"
    assert _entry(_payload(plain)) is None, "the line is drawn without being asked for"
    assert _entry(_payload(flagged)) is not None, "the switch drew no line"
    assert _without_the_ideal(flagged) == plain, \
        "switching the ideal on moved something that is not the ideal's"
    # the tick box is offered unticked, and says which line it is
    assert "<label class='lapbox idealbox'>" in plain
    assert re.search(r"name='withideal' value='1'[^>]*> ideal [0-9]+:[0-9]{2}\.[0-9]{3}</label>", plain)
    assert "name='withideal' value='1' checked" not in plain, "the box is ticked when the page opens"
    assert "ideal" not in _payload(plain), "the payload gained the block without the switch"


# ----------------------------------------------------------------------- 5. the rig's own drives
def _real_parts(monkeypatch, folder: Path) -> tuple[dict, object, dict, str]:
    """The page's own payload, the Report's ideal lap, the module's own build, and the page."""
    folders = sessions.list_session_folders(folder.parent)
    client = _client(monkeypatch, folder.parent)
    flagged = _page(client, folder.name, "tab=lines&withideal=1")
    payload = _payload(flagged)
    ideal = theory.theoretical_best(folder, folders=folders)
    built = overlay.build_line(ideal, folder, folders=folders).entry
    return payload, ideal, built, flagged


@_needs(MONZA)
def test_the_ideal_line_appears_on_the_monza_drive(monkeypatch) -> None:
    """The rig's own native drive: one more line, its own colour, its own legend entry and time."""
    monza = require(MONZA, "the 28-lap Monza drive")
    payload, ideal, built, page = _real_parts(monkeypatch, monza)
    assert ideal is not None and ideal.trusted and ideal.complete
    entry = _entry(payload)
    assert entry is not None, "the ideal line is not in the page's payload"
    assert entry["time_s"] == ideal.time_s
    assert entry["colour"] == overlay.IDEAL_COLOUR
    assert entry["colour"] not in _palette(), "the ideal wears one of the lap colours"
    assert len(entry["marks"]) == len(ideal.sectors) == len(entry["sectors"])
    assert entry["distance_m"][0] == 0.0
    assert entry["distance_m"][-1] == pytest.approx(entry["track_length_m"], abs=0.15)
    assert all(later > earlier
               for earlier, later in zip(entry["distance_m"], entry["distance_m"][1:]))
    # the legend says `ideal <clock>`, the same clock the Report's sentence prints
    assert f"ideal {_clock(ideal.time_s)}" in page
    assert "legenditem ideallegend" in page
    assert _clock(ideal.time_s) in ideal.sentence()
    # the module's own build agrees with the page's payload, point for point
    assert entry["distance_m"] == built["distance_m"]
    assert entry["x_m"] == built["x_m"] and entry["sectors"] == built["sectors"]


@_needs(NORDSCHLEIFE_1134)
def test_the_ideal_line_splices_the_nordschleife_drives(monkeypatch) -> None:
    """The rig's 11:34 drive: its ideal lap is made of sectors from two drives, on one line.

    That is the case the driver asked about — "if the ideal lap mixes sectors from different laps or
    drives, join them into one line" — on the 25 km track, where the sectors come from six laps of two
    recordings. The provenance is the ideal's own, sector for sector.
    """
    nordschleife = require(NORDSCHLEIFE_1134, "the 11:34 Nordschleife drive")
    payload, ideal, built, page = _real_parts(monkeypatch, nordschleife)
    assert ideal is not None and ideal.trusted and ideal.complete
    entry = _entry(payload)
    assert entry is not None
    assert len(entry["sectors"]) == len(ideal.sectors) == ideal.sectors_total
    assert [item["read_folder"] for item in entry["sectors"]] == \
        [str(sector.folder) for sector in ideal.sectors]
    assert [item["lap"] for item in entry["sectors"]] == [sector.lap for sector in ideal.sectors]
    assert {item["folder_name"] for item in entry["sectors"]} == \
        {Path(sector.folder).name for sector in ideal.sectors}
    assert len({(item["folder_name"], item["lap"]) for item in entry["sectors"]}) > 1, \
        "this drive's ideal lap is made of one lap, so the join is not exercised"
    assert len(entry["distance_m"]) > ideal.sectors_total
    assert entry["distance_m"][-1] == pytest.approx(entry["track_length_m"], abs=0.15)
    assert all(later > earlier
               for earlier, later in zip(entry["distance_m"], entry["distance_m"][1:]))
    assert entry["time_s"] == ideal.time_s and _clock(ideal.time_s) in page


@_needs(IMOLA_SIMHUB)
def test_the_rigs_simhub_drive_gets_the_sentence_and_no_line(monkeypatch) -> None:
    """The rig's own SimHub recording: G35e's sentence for the ideal lap, and nothing drawn."""
    simhub = require(IMOLA_SIMHUB, "the SimHub Imola drive")
    client = _client(monkeypatch, simhub.parent)
    page = _page(client, simhub.name)
    assert re.search(r"The ideal lap — [0-9:.]+ — has a line in [0-9A-Za-z_.\-]+, which recorded x/z",
                     page), "the page does not name the native drive that has the ideal's line"
    assert "idealbox" not in page
    assert _payload(page) == {}


@_needs(NORDSCHLEIFE_1901)
@_needs(NORDSCHLEIFE_1134)
def test_the_rigs_simhub_drive_names_the_native_drive_that_holds_part_of_the_line(
        monkeypatch, tmp_path) -> None:
    """The review's own pool on the rig's drives: the 19:01 SimHub window against the 11:34 native one.

    Asked for the 19:01's Lines, the ideal lap is 7:34.441: 99 of its 127 sectors were measured in the
    SimHub folder, which has no x/z, and 28 in the native folder, which has. The page must name that
    folder — "…has 28 of its 127 sectors on a line in <folder>, which recorded x/z; open that drive's
    Lines tab" — and must not claim there is no line anywhere.

    The corpus here is these two folders and nobody else, which is what makes the test independent of
    G45: asked over the whole `sessions/` folder the two windows of that evening are now **one** drive
    (the 19:01 folder and the 16:03 native one, `laps.pb.drive_pair`), and the 19:01 page names its own
    twin instead. That is a different pool and a different sentence, said by the same rule, and
    `tests/test_g45_drive_pairing.py` is where it is measured.
    """
    bridge = require(NORDSCHLEIFE_1901, "the 19:01 Nordschleife drive")
    native = require(NORDSCHLEIFE_1134, "the 11:34 Nordschleife drive")
    base = tmp_path / "sessions"
    base.mkdir()
    for folder in (bridge, native):          # on the rig both windows sit in one sessions/ folder
        (base / folder.name).symlink_to(folder, target_is_directory=True)
    _clear()
    folders = sessions.list_session_folders(base)
    here = base / bridge.name                  # the page asks about the folder in sessions/, not
    ideal = theory.theoretical_best(here, folders=folders)   # about the place it is kept
    assert ideal is not None and ideal.drives_considered == 2, \
        "the pool did not mix the two drives, so this test proves nothing"
    assert {Path(sector.folder).name for sector in ideal.sectors} == {bridge.name, native.name}
    offered, reason = overlay.offer(ideal, here, folders=folders)
    assert offered is False and reason
    assert native.name in reason, "the sentence does not name the drive that holds the line"
    assert "recorded x/z" in reason and "open that drive's Lines tab" in reason
    client = _client(monkeypatch, base)
    page = _page(client, bridge.name)
    assert native.name in page, "the SimHub drive's page does not name the folder with the line"
    # G49: this page has two sentences and only the ideal's names a folder with a line. The other one
    # is the PB's, and on this fixture the all-time best is the 19:01 drive's **own** lap 6 — its drive
    # has no native twin in this folder set, so that sentence now says exactly that instead of offering
    # to open a SimHub folder's own Lines tab (which has no line to see). The phrase the ideal prints
    # is html-escaped because it goes through `_esc`, which is what a browser shows either way.
    assert "open that drive's Lines tab" in html.unescape(page)
    assert "no native recording of that drive is on disk" in page
    assert "no native recording of the same drive" not in page, \
        "the page says the ideal has no line anywhere, though a native drive holds 28 sectors of it"
    assert _entry(_payload(page)) is None and "idealbox" not in page


# --------------------------------------------------------------------- 6. the page's own behaviour
def test_offering_the_line_reads_no_lap_file(two_drives, monkeypatch) -> None:
    """The box is on the page before the driver ticks anything, so asking "can it be drawn" is cheap.

    `offer()` answers from `laps.pb`'s cached corpus and the reference lap `charts.lines()` has already
    parsed; the laps a splice reads are read only when the line is actually drawn.
    """
    base, corner, straight = two_drives
    ideal = _ideal(corner, base)
    folders = sessions.list_session_folders(base)
    theory.forget()
    timeloss.clear_caches()
    parses: list[str] = []
    original = timeloss.LapTrace.from_csv

    def counted(path, *args, **kwargs):
        parses.append(str(path))
        return original(path, *args, **kwargs)

    monkeypatch.setattr(timeloss.LapTrace, "from_csv", staticmethod(counted))
    offered, reason = overlay.offer(ideal, corner, folders=folders)
    assert offered is True and reason is None
    offered_at = len(parses)
    assert offered_at <= 1, f"offering the line parsed {offered_at} lap files"
    drawn = overlay.build_line(ideal, corner, folders=folders)
    assert drawn.added and len(parses) > offered_at, "the splice read nothing at all"


def test_the_hover_over_the_ideal_line_names_the_sector_lap_and_drive(two_drives, monkeypatch) -> None:
    """G44, the driver's own sentence, executed: the readout says sector, lap and drive.

    The served page's scripts run in `quickjs` against the DOM stub `test_l14_page_scripts.py` uses,
    and a mousemove is dispatched at a point of the ideal line: the readout must name the sector that
    point belongs to, the lap that measured it and the folder that lap was driven in.
    """
    base, corner, straight = two_drives
    client = _client(monkeypatch, base)
    page = _page(client, corner.name, "tab=lines&withideal=1")
    entry = _entry(_payload(page))
    assert entry is not None
    index = next(at for at, distance in enumerate(entry["distance_m"])
                 if distance > RING.length_m * 0.5 and entry["point_sector"][at] != 1)
    sector = entry["point_sector"][index]
    source = next(item for item in entry["sectors"] if item["sector"] == sector)
    context = _context(page)
    point = json.loads(str(context.eval(
        "(function () { const lap = LINES.laps[LINES.laps.length - 1];"
        " if (!lap.ideal) return JSON.stringify({});"
        f" const i = {index};"
        " const rect = document.getElementById('lineview').getBoundingClientRect();"
        " const scale = Math.min(944 / VIEW.w, 496 / VIEW.h);"
        " const ox = 10 + (960 - VIEW.w * scale) / 2, oy = 10 + (500 - VIEW.h * scale) / 2;"
        " return JSON.stringify({clientX: rect.left + (ox + (lap.x_m[i] - VIEW.x) * scale) / 980 *"
        " rect.width, clientY: rect.top + (oy + (lap.z_m[i] - VIEW.z) * scale) / 520 * rect.height,"
        " distance: lap.distance_m[i]}); })()")))
    assert point, "the page carries no ideal line to hover"
    context.eval("__fire(document.getElementById('lineview'), 'mousemove', %s);"
                 % json.dumps({"clientX": point["clientX"], "clientY": point["clientY"],
                               "target": None}))
    readout = str(context.eval("document.getElementById('lineinfo').textContent"))
    assert "ideal" in readout, readout
    assert f"sector {sector} (" in readout, readout
    assert f"lap {source['lap']} of {source['folder_name']}" in readout, readout
    # …and the sector's start is drawn as a tick on the line, with a sentence saying which it is
    titles = json.loads(str(context.eval(
        "(function () { const nodes = document.getElementById('lineview').children;"
        " const out = []; for (const node of nodes) {"
        "  for (const child of (node.children || [])) {"
        "   if (child.tagName === 'title') out.push(child.textContent); } }"
        " return JSON.stringify(out); })()")))
    assert any(text.startswith("sector 1 starts at 0 m") for text in titles), titles


def test_the_ideal_counts_towards_the_six_places(two_drives, monkeypatch) -> None:
    """G44: the ideal's box is one of the six, like the PB's — and the switch survives a re-render.

    Executed, not read: six boxes are ticked (four laps, the PB and the ideal), a seventh click is
    refused with the page's own sentence, and a reload carries `&withideal=1` with `&withpb=1`.
    """
    base, corner, straight = two_drives
    client = _client(monkeypatch, base)
    page = _page(client, corner.name, "tab=lines&withideal=1")
    assert "<label class='lapbox idealbox'>" in page
    context = _context(page)
    result = json.loads(str(context.eval("""
(function () {
  const form = document.getElementById('lapform');
  form.innerHTML = '';
  const made = [];
  function add(flags) {
    const node = document.createElement('input');
    node.value = String(made.length + 1);
    node.checked = true;
    node.dataset = {session: 'S', tab: 'lines'};
    for (const key in flags) node.dataset[key] = flags[key];
    form.appendChild(node);
    made.push(node);
    return node;
  }
  for (let i = 0; i < 4; i += 1) add({});
  add({pb: '1'});
  add({ideal: '1'});
  const seventh = add({});
  __fire(form, 'change', {target: seventh});
  const refused = seventh.checked === false;
  const note = document.getElementById('lapnote').textContent;
  made[0].checked = false;             // room for the seventh: the address must keep both switches
  __fire(form, 'change', {target: made[0]});
  return JSON.stringify({refused: refused, note: note, href: location.href});
})()
""")))
    assert result["refused"] is True, "the seventh place was accepted"
    assert "6 laps is the maximum" in result["note"], result["note"]
    assert "withpb=1" in result["href"] and "withideal=1" in result["href"], result["href"]
    assert "laps=2,3,4&tab=lines&withpb=1&withideal=1" in result["href"], result["href"]
