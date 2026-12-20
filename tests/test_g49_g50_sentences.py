"""G49 and G50 — the two sentences: the one that was false, and the one that was missing.

**G49 (found in review, F6).** The Lines tab has no x/z on a SimHub recording, so it
says where the all-time best's line is instead (G35e). v0.3.19 built that sentence out of
`pb.native_folder or pb.folder`, which is the right folder only while a native recording of the PB's
drive is on disk: on a SimHub drive whose all-time best is **its own lap** — no native twin, so
`native_folder` is `None` — the page said that same SimHub folder "recorded x/z", which it never did.
The driver asked for G44's treatment: name the native folder that really has the line, or say no native
recording of that drive is on disk.

**G50 (v0.3.19 check, F1).** `analysis.theory.theoretical_best` answers `None` when there is nothing to
add up — the rig's 15:47 Nordschleife drive, whose only remaining laps do not qualify — and the Report
and the Lines tab printed nothing at all. `None` has no object to carry `untrusted_because`, so the
reason is built where the call is made (`core.ideal_reason`), naming the rule of `laps.pb.qualifying`
that refused every lap, and printing **no** ideal time.

What this module holds, in the order it does:

* the two pages, on the rig's 15:47 shape rebuilt from `ingest.synthetic` (one spun lap left), and on
  a drive whose only lap is a part-lap;
* `refused_by` against `qualifying` over **every lap of every drive on this machine**, and over a
  hand-built table with one lap per rule — the sentence cannot name a rule the foundation did not use;
* the G49 sentence in its three cases (native twin on disk, the PB is this page's own native folder,
  no native recording at all), on synthetic folders and on the rig's drives where this machine has
  them;
* the negative: a drive that *has* an ideal lap never reads "nothing to sum", so the new sentence
  cannot leak onto a page that has a number to print.

The fixtures are the ones the repository already uses for these pages: `ingest.synthetic.write_session`
writes a real session folder through the recorder, `core.manage.delete_laps` deletes laps the way the
driver's page does, and `real_drives` finds the rig's drives by name wherever this machine keeps them.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from real_drives import all_drives, drive, needs, require

from analysis import series, theory
from core import ideal_reason, manage, serve
from core.contract import CANONICAL_COLUMNS, Frame, SessionMeta
from core.session import list_session_folders, summary
from ingest.recorder import Recorder
from ingest.synthetic import SyntheticTrack, simulate, write_session
from laps import pb as pb_mod
from laps.read import clear_cache

RING = SyntheticTrack("Test Ring", "GP", 4_300.0, 2, corners=8, corner_radius_m=20.0)
#: A one-lap-a-second kind of profile: any profile does, as long as it is the same one everywhere.
CORNER = dict(v_max_kmh=240.0, brake_g=1.15, accel_g=0.55, lat_g=1.45)

#: The rig's drives this machine may or may not carry. The 15:47 folder is G50's own case; the
#: SimHub Imola folder is G49's (a SimHub recording whose drive *does* have a native twin).
# the rig's own drive, by its own name: 2026-12-01 15:47 **-3**, the native window (G52). The
# synthetic shape below is renamed to the 29 Nov name and is a different thing.
NORDSCHEIFE_1547 = drive("2026-12-01_1547_ams2_nurburgring-2020_formula-hitech-gen1-model3-3")
IMOLA_SIMHUB = drive("2026-11-30_0014_ams2_imolaams2_formula-hitech-gen1-model3-2")
IMOLA_NATIVE = drive("2026-11-30_0014_ams2_imolaams2_formula-hitech-gen1-model3-3")

#: The two words every G50 sentence carries, and the clock a page would print if it invented a time.
NOTHING = "nothing to sum"
CLOCK = re.compile(r"\d+:\d\d\.\d\d\d")


# ---------------------------------------------------------------------------------------- fixtures
def _clear() -> None:
    """Every cache that could hold a folder's answer, a grid, a report or a page."""
    clear_cache()
    pb_mod.forget()
    theory.forget()
    series.clear_cache()
    serve._REPORT_CACHE.clear()
    serve._service = None


@pytest.fixture(autouse=True)
def fresh(tmp_path_factory):
    """Every test measures its own grids in its own folder, and nothing is answered from another's."""
    theory.set_store_directory(tmp_path_factory.mktemp("grids"))
    _clear()
    yield
    theory.forget()
    theory.set_store_directory(None)
    _clear()


@pytest.fixture()
def base(tmp_path) -> Path:
    """A sessions folder of this test's own — the one the app serves (`SESSIONS_DIR`)."""
    root = tmp_path / "sessions"
    root.mkdir()
    return root


def _client(monkeypatch, base: Path):
    from fastapi.testclient import TestClient

    monkeypatch.setattr(serve, "SESSIONS_DIR", base)
    monkeypatch.setattr(serve, "_service", None)
    _clear()
    return TestClient(serve.app)


def _page(client, folder: Path, tab: str = "report", query: str = "") -> str:
    url = f"/session/{folder.name}?tab={tab}{query}"
    response = client.get(url)
    assert response.status_code == 200, (url, response.status_code)
    return response.text


def _ideal_paragraph(page: str) -> str:
    """The Report's ideal-lap paragraph exactly as the page printed it, or "" when it has none."""
    marker = "<p class='ideal muted'>"
    if marker not in page:
        return ""
    rest = page.split(marker, 1)[1]
    return marker + rest.split("</p>", 1)[0] + "</p>"


def _note_saying(page: str, words: str) -> str:
    """The first `<p class='muted'>` paragraph of `page` containing `words`, or "" when there is none."""
    for match in re.finditer(r"<p class='muted'>.*?</p>", page, re.S):
        if words in match.group(0):
            return match.group(0)
    return ""


def _rename(folder: Path, base: Path, name: str) -> Path:
    """Give a synthetic folder the name of the drive it stands in for (the rig's own session id)."""
    return folder.rename(base / name)


def _retime(folder: Path, date_utc: str) -> Path:
    """The date the drive was driven: it is what `laps.pb` pairs drives by."""
    path = folder / "session.json"
    meta = json.loads(path.read_text(encoding="utf-8"))
    meta["date_utc"] = date_utc
    path.write_text(json.dumps(meta), encoding="utf-8")
    return folder


def _rig_1547_shape(base: Path) -> Path:
    """The rig's 15:47 drive: three laps, the last one spun, and only the spun lap left.

    Built the way `tests/test_g40b_lines_gain_pb.py` builds it (the driver deleted the other laps),
    and named with the rig's own session id so a reader of a failure knows which drive it stands for.
    """
    folder = write_session(base, RING, laps=3, spin_lap=3, hz=20.0)
    folder = _rename(folder, base, "2026-11-29_1547_ams2_nurburgring-2020_formula-hitech-gen1-model3")
    _retime(folder, "2026-11-29T15:47:00Z")
    manage.delete_laps(folder, [1, 2])
    _clear()
    return folder


def _part_lap_drive(base: Path, fraction: float = 0.89) -> Path:
    """One drive whose only lap stops after `fraction` of the track, as the rig's crash lap did.

    The **stream** stops there, not the claim: the recorder writes the shortened lap and
    `session.json` still says it was driven (`type: in`, `valid: true`, a time), and the reader is the
    one that measures the 89 % — which is the answer the sentence has to name. The 15:47 Nordschleife
    drive's lap 4 is this shape (the car crashed at 22.5 km of 25.4 km and the game sent it to the
    pits), and it is why the reader, not `session.json`, is the authority on coverage.
    """
    rows = [row for row in simulate(RING, laps=1, hz=20.0)
            if row["lap"] == 1 and row["lap_dist_m"] <= fraction * RING.length_m]
    assert rows, "the fixture kept no rows"
    folder = _write(base, rows)
    _clear()
    return folder


def _simhub_only(base: Path, *, date_utc: str = "2026-12-01T09:00:00Z", laps: int = 2) -> Path:
    """A drive recorded through the bridge only: no x/z at all (B7), and no native twin on disk."""
    return _write(base, simulate(RING, laps=laps, hz=20.0, **CORNER), source="simhub",
                  date_utc=date_utc, no_positions=True)


def _write(base: Path, rows: list[dict], *, source: str = "native_ams2",
           date_utc: str = "2026-12-01T09:00:00Z", no_positions: bool = False) -> Path:
    """One session folder from simulated rows; `no_positions` writes the empty x/z a bridge has."""
    meta = SessionMeta(track=RING.name, layout=RING.layout, car="F-HIT G1", car_class="F-HIT",
                       date_utc=date_utc, game="AMS2", source=source, sample_hz=20.0,
                       track_length_m=RING.length_m)
    channels = {"game": "AMS2", "source": source, "sample_hz": 20.0,
                "distance_source": "synthetic",
                "channels": {name: True for name in CANONICAL_COLUMNS[1:]},
                "wheel_rps_unit": "rev_per_s_synthetic", "gravity_m_s2": 9.81,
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
    """Give every lap of a synthetic folder the same conditions (the contract's comparison key)."""
    path = folder / "session.json"
    meta = json.loads(path.read_text(encoding="utf-8"))
    for lap in meta["laps"]:
        lap["conditions"] = dict(conditions)
    path.write_text(json.dumps(meta), encoding="utf-8")
    _clear()
    return folder


# ------------------------------------------------------------------------- G50: the missing sentence
def test_the_1547_shape_prints_why_on_the_report_instead_of_nothing(base, monkeypatch) -> None:
    """F1's page: "No timed lap to compare …" and then the reason, where v0.3.19 said nothing."""
    folder = _rig_1547_shape(base)
    client = _client(monkeypatch, base)
    page = _page(client, folder)

    assert "No timed lap to compare against the best yet." in page
    ideal = _ideal_paragraph(page)
    assert ideal, "the Report still prints nothing at all where the ideal lap would be"
    assert NOTHING in ideal, ideal
    # the rule that refused the drive's one remaining lap, in the authority's own words
    assert "lap 3 is invalid" in ideal, ideal
    # and it stands where G43 put the ideal lap: last in the section, once, and no number
    assert ideal + "<script>" in page, "the reason is not the last thing the section says"
    assert page.count("<p class='ideal muted'>") == 1, "the reason is printed twice"
    assert "your ideal lap is" not in page
    assert not CLOCK.search(ideal), f"the sentence invented a time: {ideal}"


def test_the_1547_shape_prints_why_on_lines_without_the_hidden_switch(base, monkeypatch) -> None:
    """G50 asks for the Lines tab too, and there is no box to tick: the switch cannot be the only door."""
    folder = _rig_1547_shape(base)
    client = _client(monkeypatch, base)

    plain = _page(client, folder, "lines")
    note = _note_saying(plain, NOTHING)
    assert note, "the Lines tab says nothing about the ideal lap"
    assert "lap 3 is invalid" in note, note
    assert not CLOCK.search(note), f"the sentence invented a time: {note}"

    # the same words with the switch the driver had to type, and no tick box to offer
    switched = _page(client, folder, "lines", "&withideal=1")
    assert "data-ideal='1'" not in switched, "a drive with no ideal lap offered a box"
    assert NOTHING in switched


def test_the_reason_names_the_rule_that_refused_every_lap(base, monkeypatch) -> None:
    """The rules are `qualifying`'s five; a part-lap is named by how much of the track its rows cover."""
    folder = _part_lap_drive(base)
    rows = summary(folder).get("lap_details") or []
    assert rows and not pb_mod.qualifying(summary(folder)), \
        f"the fixture is not refused: {[(row.get('type'), row.get('whole')) for row in rows]}"
    assert theory.theoretical_best(folder, folders=list_session_folders(base)) is None

    page = _page(_client(monkeypatch, base), folder)
    ideal = _ideal_paragraph(page)
    assert NOTHING in ideal, ideal
    assert re.search(r"lap 1 .*(in-lap|part|covers? )", ideal), ideal
    assert "89 %" in ideal, f"the sentence does not say how much of the lap the rows cover: {ideal}"


def test_a_drive_with_an_ideal_lap_never_reads_nothing_to_sum(base, monkeypatch) -> None:
    """The new sentence is the `None` branch only: a drive with a number keeps its old paragraph."""
    folder = _write(base, simulate(RING, laps=2, hz=20.0, **CORNER))
    _conditions(folder, label="dry", temp_band="cold")
    client = _client(monkeypatch, base)
    ideal = theory.theoretical_best(folder, folders=list_session_folders(base))
    assert ideal is not None and ideal.trusted, "the fixture lost the ideal lap it exists for"

    page = _page(client, folder)
    assert NOTHING not in page
    assert _ideal_paragraph(page).startswith("<p class='ideal muted'>your ideal lap is"), \
        _ideal_paragraph(page)
    assert NOTHING not in _page(client, folder, "lines")


def test_every_real_drive_that_has_an_ideal_lap_keeps_its_old_paragraph() -> None:
    """Over the rig's drives the repository carries: the sentence never replaces a number.

    The `None` branch is the only one that prints "nothing to sum", so a drive whose ideal lap exists
    must still read `your ideal lap is …` (or, where the sum may not be quoted, `your ideal lap cannot
    be quoted: …`, G35d's own sentence) — the new answer is additive, not a replacement.
    """
    drives = all_drives()
    answered = 0
    for folder in drives:
        ideal = theory.theoretical_best(folder, folders=drives)
        if ideal is None:
            continue
        answered += 1
        assert ideal.sentence().startswith(("your ideal lap is", "your ideal lap cannot be quoted")), \
            ideal.sentence()
        assert NOTHING not in ideal.sentence(), ideal.sentence()
    assert answered >= 5, f"only {answered} drives answered an ideal lap: the check is vacuous"


# ------------------------------------------------------------- G50: the reason agrees with the rule
def _row(number: int, **fields) -> dict:
    """One lap of `lap_details`, hand built: the fields `StatedLap.to_dict()` writes."""
    row = {"number": number, "type": "timed", "valid": True, "usable": True, "time_s": 100.0,
           "readable": True, "possible": True, "whole": True, "coverage": 1.0, "why_not": None,
           "reason": None, "validity_text": "valid", "impact": False, "state_text": None}
    row.update(fields)
    return row


def test_each_of_qualifying_s_rules_is_named_and_the_laps_it_keeps_pass() -> None:
    """One lap per rule, refused exactly as `laps.pb.qualifying` refuses it — and one it keeps."""
    refused = [
        (_row(1, type="out"), "out-lap"),
        (_row(2, valid=False, usable=False, validity_text="invalid – crashed (inferred)"), "invalid"),
        (_row(3, whole=False, coverage=0.89), "89 %"),
        (_row(4, possible=False), "no whole lap of this track"),
        (_row(5, time_s=None), "no recorded lap time"),
    ]
    for row, words in refused:
        said = ideal_reason.refused_by(row)
        assert said and words in said, (row["number"], said)
        assert pb_mod.qualifying({"lap_details": [row]}) == [], \
            f"lap {row['number']} is refused by the sentence and kept by `qualifying`"
    kept = _row(6)
    assert ideal_reason.refused_by(kept) is None
    assert [row["number"] for row in pb_mod.qualifying({"lap_details": [kept]})] == [6]


def test_the_sentence_and_qualifying_agree_on_every_lap_of_every_drive_here() -> None:
    """The whole point: a page cannot name a rule the foundation did not use.

    Runs on the eight drives the repository carries and on the rig's forty when it is run there. The
    correspondence is exact both ways — every lap `qualifying` keeps has no refusal to name, and every
    lap it refuses has one — and the refusals really occur, so the check is not vacuous.
    """
    drives = all_drives()
    assert drives, "no drive on this machine: the check would be vacuous"
    checked = refused = 0
    kinds: set[str] = set()
    for folder in drives:
        answer = summary(folder)
        kept = {row.get("number") for row in pb_mod.qualifying(answer)}
        for row in answer.get("lap_details") or []:
            said = ideal_reason.refused_by(row)
            if row.get("type") != "timed":
                kinds.add("type")
            elif not row.get("valid"):
                kinds.add("valid")
            elif not row.get("usable"):
                kinds.add("usable")
            elif row.get("whole") is False:
                kinds.add("whole")
            elif row.get("possible") is False:
                kinds.add("possible")
            elif not isinstance(row.get("time_s"), (int, float)) or not row["time_s"] > 0:
                kinds.add("time")
            checked += 1
            if row.get("number") in kept:
                assert said is None, f"{folder.name} lap {row.get('number')}: kept but refused — {said}"
            else:
                refused += 1
                assert said, f"{folder.name} lap {row.get('number')}: refused and not named"
    assert checked > 50 and refused > 10, f"only {checked} laps, {refused} refused"
    # The corpus reaches the first rules on its own; `whole` (a part-lap the reader types `in`) and
    # `possible` are exercised by the hand-built table above, so this only has to prove the check is
    # not vacuous on the real drives.
    assert {"type", "valid"} <= kinds, f"the corpus does not exercise the rules: {kinds}"


# ------------------------------------------------------------- G49: the sentence that was not true
def test_a_simhub_drive_whose_pb_is_its_own_lap_names_no_folder_with_xz(base, monkeypatch) -> None:
    """F6: v0.3.19 said "has a line in <this SimHub folder>, which recorded x/z" — it recorded none."""
    folder = _simhub_only(base)
    _conditions(folder, label="dry", temp_band="cold")
    client = _client(monkeypatch, base)
    best = pb_mod.personal_best(folder, folders=list_session_folders(base))
    assert best is not None and Path(best.folder) == folder, "the fixture's PB is not its own lap"
    assert best.native_folder is None, "the fixture grew a native twin"

    page = _page(client, folder, "lines")
    assert "No x/z positions in this session" in page
    note = _note_saying(page, "The all-time best")
    assert note, "the page says nothing about where the all-time best's line is"
    assert "recorded x/z" not in note, f"the page claims a SimHub folder recorded x/z: {note}"
    assert "no native recording of that drive is on disk" in note, note
    assert "SimHub" in note, note
    assert re.search(r"PB \d+:\d\d\.\d\d\d", note), note


def test_a_native_twin_on_disk_is_named_and_opened(base, monkeypatch) -> None:
    """The case v0.3.19 got right must not regress: the sentence names the folder that has the line."""
    native = _write(base, simulate(RING, laps=2, hz=20.0, **CORNER), date_utc="2026-12-01T09:00:00Z")
    simhub = _write(base, simulate(RING, laps=2, hz=20.0, **CORNER), source="simhub",
                    date_utc="2026-12-01T09:00:15Z", no_positions=True)
    for folder in (native, simhub):
        _conditions(folder, label="dry", temp_band="cold")
    from core import serve as serve_module

    # asked for by itself: otherwise the Lines tab opens the native recording straight away
    monkeypatch.setattr(serve_module, "_native_copy", lambda session_id: None)
    client = _client(monkeypatch, base)

    page = _page(client, simhub, "lines")
    note = _note_saying(page, "The all-time best")
    assert f"has a line in <span class='mono'>{native.name}</span>, which recorded x/z" in note, note
    assert "open that drive's Lines tab" in note, note
    assert "no native recording of that drive" not in note


def test_the_three_cases_of_the_pb_sentence_are_one_function(base) -> None:
    """`_pb_line_note` alone, on the three folders a PB can point at — no page, no caches."""
    from core.serve_tabs import _pb_line_note
    from laps.pb import PersonalBest

    here = base / "2026-12-01_0900_ams2_test-ring_f-hit-g1"
    here.mkdir()
    native = base / "2026-12-01_0900_ams2_test-ring_f-hit-g1-native"
    native.mkdir()
    elsewhere = base / "2026-12-01_1400_ams2_test-ring_f-hit-g1"

    def best(folder: Path, twin: Path | None, source: str = "simhub") -> PersonalBest:
        return PersonalBest(session_id=folder.name, folder=folder, lap=2, time_s=92.95,
                            date_utc="2026-12-01T09:00:00Z", conditions={}, source=source,
                            native_folder=twin)

    named = _pb_line_note(best(elsewhere, native), here)
    assert f"has a line in <span class='mono'>{native.name}</span>, which recorded x/z" in named, named

    own = _pb_line_note(best(here, here, source="native_ams2"), here)
    assert "is this drive's own lap" in own and "cannot be drawn here" in own, own
    assert "which recorded x/z" not in own, own

    none = _pb_line_note(best(here, None), here)
    assert "is this drive's own lap" in none, none
    assert "no native recording of that drive is on disk" in none, none
    assert "which recorded x/z" not in none, none

    elsewhere_none = _pb_line_note(best(elsewhere, None), here)
    assert f"is a lap of <span class='mono'>{elsewhere.name}</span>" in elsewhere_none, elsewhere_none
    assert "no native recording of that drive is on disk" in elsewhere_none, elsewhere_none


# ------------------------------------------------------------------------------- the rig's own drives
@needs(IMOLA_SIMHUB, "the SimHub Imola drive")
def test_the_rigs_simhub_drive_still_names_the_native_folder_that_has_the_line(monkeypatch) -> None:
    """A SimHub recording of a drive whose native twin is on disk: G35e's words, unchanged."""
    simhub = require(IMOLA_SIMHUB, "the SimHub Imola drive")
    native = drive("2026-11-30_0014_ams2_imolaams2_formula-hitech-gen1-model3-3")
    client = _client(monkeypatch, simhub.parent)
    best = pb_mod.personal_best(simhub, folders=list_session_folders(simhub.parent))
    if best is None or best.native_folder is None:
        pytest.skip("this machine's copy of the SimHub Imola drive has no native twin on disk")

    page = _page(client, simhub, "lines")
    note = _note_saying(page, "The all-time best")
    assert Path(best.native_folder).name in note, note
    assert "which recorded x/z" in note, note
    if native.is_dir():
        assert native.name == Path(best.native_folder).name


@needs(NORDSCHEIFE_1547, "the native 15:47 Nordschleife drive")
def test_the_rigs_1547_drive_says_why_on_the_report_and_on_lines(monkeypatch) -> None:
    """F1 itself: on the rig this is the drive with no ideal lap — and it must say why, twice."""
    folder = require(NORDSCHEIFE_1547, "the native 15:47 Nordschleife drive")
    client = _client(monkeypatch, folder.parent)
    ideal = theory.theoretical_best(folder, folders=list_session_folders(folder.parent))
    if ideal is not None:
        pytest.skip("this machine's 15:47 drive has an ideal lap: the F1 shape is not in it")

    page = _page(client, folder)
    sentence = _ideal_paragraph(page)
    assert NOTHING in sentence, page[:400]
    assert not CLOCK.search(sentence), f"the sentence invented a time: {sentence}"
    lines = _page(client, folder, "lines")
    assert NOTHING in _note_saying(lines, NOTHING), "the Lines tab says nothing about it"
