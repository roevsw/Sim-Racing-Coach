"""Duels by file: one lap in one file the driver sends, compared on the other PC.

What is pinned here, and why each one would catch a real fault:

* **the file**: one self-contained zip holding a description (sender name if chosen, car, track,
  layout, lap time, date, conditions, optional deadline, the "this file can be edited" note) and,
  when ticked, the lap's own trace columns in the app's lap CSV format; the trace carries a
  SHA-256 checksum and the file states plainly that a checksum is not a signature;
* **the export**: only a whole, valid timed lap (`laps.pb.qualifying`) can be sent; a lap that is
  not in the drive, an invalid lap, a bad deadline or a too-long name is a sentence and makes
  nothing; a named friend's drive carries its name unless the driver changes the box;
* **the import**: every bad file is a sentence and writes nothing — not a zip, no duel
  description, another format version, no car or lap, a damaged description, a trace whose bytes
  or checksum disagree, a trace whose own clock disagrees with the lap time the file states, a
  file over the size bound, a zip with a path that leaves its folder; importing the same bytes
  twice is one duel; forgetting a duel removes its file and its unpacked trace;
* **the comparison**: against the owner's own whole, valid timed laps of the same car, track and
  layout only (`core.driver.key` is `""`; a friend's faster local drive is not the owner's lap; one
  drive recorded by two windows counts once, the native copy kept); the gap is the stated lap time
  against the best local lap; with a trace, the curve and the per-corner losses come from
  `analysis.timeloss` (the additivity identity holds) and the page shows where the time differs
  and against which local lap (`?against=`); without a trace or without a local lap, a sentence
  and no invented curve;
* **the duel never enters the owner's pool**: no byte of any drive changes, `laps.pb` answers do
  not move, and the imported file lives under the state root (`duels/` and `.cache/duels/`);
* **honesty in words**: no server, the deadline is a date in the file that nobody enforces, the
  file's numbers are the sender's word, a checksum is not a signature — on the pages that show a
  duel;
* **the switch**: duels by file can be switched off in `duel-settings.json`; off, the pages say
  so, the session page's link is gone and import, export and the comparison refuse in sentences;
* **no network, no external asset, no script of its own**: every page renders with `urlopen`
  refused, names no host but the SVG namespace, carries no `<script>` in the duel body, and shows
  no file path in its visible text;
* **backup**: `duel-settings.json` and `duels/` travel in a backup and come back on a restore;
* **the real 12 Dec Nürburgring drive**: one real lap exported and imported, its stated time
  against the drive's own qualifying laps, its trace read by `analysis.timeloss`.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import re
import shutil
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from analysis import theory, timeloss
from core import backup, driver, duel, serve
from core import session as sessions
from core.contract import CANONICAL_COLUMNS
from core.session import SessionMeta
from ingest.recorder import Recorder
from ingest.synthetic import Frame, SyntheticTrack, simulate
from laps import pb
from real_drives import drive, needs
from page_paths import assert_no_paths, visible_text

RING = SyntheticTrack("Duel Ring", "GP", 4_300.0, 2, corners=8, corner_radius_m=20.0)
OTHER = SyntheticTrack("Other Ring", "GP", 3_800.0, 3, corners=6, corner_radius_m=20.0)

#: Three speed profiles: the quick one is several seconds a lap faster than the slow one.
SLOW = {"v_max_kmh": 200.0, "lat_g": 1.15, "accel_g": 0.4, "brake_g": 0.9}
MID = {"v_max_kmh": 240.0, "lat_g": 1.3, "accel_g": 0.5, "brake_g": 1.0}
QUICK = {}

NATIVE = "2026-12-12_0335_ams2_nurburgring-2020_formula-hitech-gen1-model3-2"
REAL = drive(NATIVE)
NEEDS_REAL = pytest.mark.skipif(not (REAL / "session.json").is_file(),
                                reason="the 12 Dec Nürburgring native recording is not on this "
                                       "machine")


# ----------------------------------------------------------------------------------- fixtures
def _drive(base: Path, *, date_utc: str, profile: dict | None = QUICK, laps: int = 3,
           track: SyntheticTrack = RING, spin_lap: int | None = None,
           source: str = "synthetic", car: str = "F-HIT G1") -> Path:
    """A real recorded synthetic drive (`Recorder`), with the date its folder name carries."""
    params = profile if profile is not None else QUICK
    rows = simulate(track, laps=laps, hz=20.0, spin_lap=spin_lap, **params)
    meta = SessionMeta(track=track.name, layout=track.layout, car=car, car_class="F-HIT",
                       date_utc=date_utc, game="AMS2", source=source, sample_hz=20.0,
                       track_length_m=track.length_m)
    channels = {"game": "AMS2", "source": source, "sample_hz": 20.0,
                "distance_source": "synthetic",
                "channels": {name: True for name in CANONICAL_COLUMNS[1:]}}
    recorder = Recorder(Path(base), meta, channels)
    for row in rows:
        recorder.add(Frame(t_s=row["t_s"],
                           values={key: value for key, value in row.items()
                                   if key not in ("t_s", "lap")},
                           lap=row["lap"]))
    return recorder.close().root


def _fresh() -> None:
    from core import serve_tabs, verdicts
    from laps import read as laps_read

    pb.forget()
    theory.forget(memory_only=True)
    verdicts.forget()
    laps_read.clear_cache()
    timeloss.clear_caches()
    serve._REPORT_CACHE.clear()
    try:
        serve_tabs._SERIES_CACHE.clear()
    except Exception:
        pass


@pytest.fixture()
def world(tmp_path, monkeypatch):
    """Its own state root and sessions folder, both in the test's temporary folder."""
    state_root = tmp_path / "state"
    state_root.mkdir()
    sessions_dir = tmp_path / "sessions"
    sessions_dir.mkdir()
    monkeypatch.setenv("SIMCOACH_STATE_ROOT", str(state_root))
    monkeypatch.setattr(serve, "SESSIONS_DIR", sessions_dir)
    monkeypatch.setattr(serve, "_service", None)
    _fresh()
    yield sessions_dir, state_root
    _fresh()


@pytest.fixture()
def client(world):
    return TestClient(serve.app)


def _tree(root: Path) -> dict[str, tuple[int, int]]:
    return {item.relative_to(root).as_posix(): (item.stat().st_size, item.stat().st_mtime_ns)
            for item in root.rglob("*") if item.is_file()}


def _duel_bytes(sender: Path, lap: int, *, name: str = "", trace: bool = True,
                deadline: str = "") -> bytes:
    """One duel file built from a drive that is not in the receiver's sessions folder."""
    blob, _filename, _manifest = duel.build_duel(
        sender, lap, name=name, include_trace=trace, deadline=deadline,
        now=datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc))
    return blob


def _sender_pc(sessions_dir: Path) -> Path:
    """The sender's own folder, beside the receiver's sessions folder — never inside it."""
    folder = sessions_dir.parent / "sender_pc"
    folder.mkdir(exist_ok=True)
    return folder


def _export(client, folder: Path, *, lap: int, name: str = "", trace: bool = True,
            deadline: str = "") -> bytes:
    params = {"lap": str(lap)}
    if name:
        params["name"] = name
    if trace:
        params["trace"] = "1"
    if deadline:
        params["deadline"] = deadline
    response = client.get(f"/session/{folder.name}/duel/download", params=params)
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/zip"
    assert response.headers["content-disposition"].startswith('attachment; filename="simcoach-duel-')
    return response.content


def _members(blob: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(blob)) as zipped:
        return {info.filename: zipped.read(info) for info in zipped.infolist()}


def _manifest(blob: bytes) -> dict:
    return json.loads(_members(blob)["duel.json"].decode("utf-8"))


def _repack(manifest: dict, trace: bytes | None = None) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zipped:
        zipped.writestr("duel.json", json.dumps(manifest, indent=1).encode("utf-8"))
        if trace is not None:
            zipped.writestr("lap.csv", trace)
    return buffer.getvalue()


def _import_form(client, blob: bytes, name: str = "duel.zip"):
    return client.post("/duels/import", files={"duel": (name, blob, "application/zip")},
                       follow_redirects=False)


def _imported_ids() -> list[str]:
    return [stored.id for stored in duel.list_duels()]


# ------------------------------------------------------------------ 1. export, import, compare
def test_one_lap_round_trip_shows_the_gap_and_where_time_differs(world, client) -> None:
    sessions_dir, state_root = world
    owner = _drive(sessions_dir, date_utc="2026-12-01T10:00:00Z", profile=SLOW, laps=3)
    sender = _drive(_sender_pc(sessions_dir), date_utc="2026-12-02T10:00:00Z", profile=QUICK,
                    laps=3)
    assert pb.qualifying(sessions.summary(owner)) and pb.qualifying(sessions.summary(sender))
    sender_rows = pb.qualifying(sessions.summary(sender))
    owner_rows = pb.qualifying(sessions.summary(owner))
    lap = int(sender_rows[0]["number"])
    blob = _duel_bytes(sender, lap, name="Alice", trace=True, deadline="2026-12-31")
    members = _members(blob)
    assert sorted(members) == ["duel.json", "lap.csv"]
    manifest = _manifest(blob)
    assert manifest["format"] == duel.FORMAT
    assert manifest["note"] == duel._MANIFEST_NOTE
    assert "can be edited" in manifest["note"] and "checksum" in manifest["note"]
    assert manifest["from"] == {"name": "Alice"}
    assert (manifest["car"], manifest["track"], manifest["layout"]) == (
        "F-HIT G1", "Duel Ring", "GP")
    assert manifest["lap"]["number"] == lap
    assert manifest["lap"]["time_s"] == pytest.approx(float(sender_rows[0]["time_s"]))
    assert manifest["deadline"] == "2026-12-31"
    trace_meta = manifest["trace"]
    csv_bytes = members["lap.csv"]
    assert trace_meta["file"] == "lap.csv"
    assert trace_meta["bytes"] == len(csv_bytes)
    assert trace_meta["sha256"] == hashlib.sha256(csv_bytes).hexdigest()
    header = csv_bytes.decode("utf-8").splitlines()[0].split(",")
    assert header[0] == "t_s" and "lap_dist_m" in header
    assert set(header) <= set(timeloss.TRACE_COLUMNS)
    assert trace_meta["rows"] == len(csv_bytes.decode("utf-8").splitlines()) - 1
    assert trace_meta["columns"] == header
    # the pages before an import make no request and say what the feature is
    home = client.get("/duels")
    assert home.status_code == 200
    assert "no server" in home.text.lower()
    assert "checksum is not a signature" in home.text
    # the export page of the owner's own drive: its form is a plain GET download
    export_page = client.get(f"/session/{owner.name}/duel")
    assert export_page.status_code == 200
    assert "no server, so nobody enforces it" in export_page.text
    assert "Export the duel file" in export_page.text
    assert "<script" not in duel.session_duel_body(owner, owner.name,
                                                    report=sessions.summary(owner))
    assert "<script" not in duel.duels_body()
    # the route's own export of the owner's best lap downloads the same kind of file
    route_blob = _export(client, owner, lap=int(owner_rows[0]["number"]), name="Owner",
                         trace=True)
    route_manifest = _manifest(route_blob)
    assert route_manifest["from"] == {"name": "Owner"}
    assert route_manifest["lap"]["time_s"] == pytest.approx(float(owner_rows[0]["time_s"]))
    assert sorted(_members(route_blob)) == ["duel.json", "lap.csv"]
    # import through the page's own form (multipart, no script)
    response = _import_form(client, blob)
    assert response.status_code == 303, response.text
    location = response.headers["location"]
    assert re.fullmatch(r"/duels/[0-9a-f]{16}", location), location
    page = client.get(location)
    assert page.status_code == 200
    text = page.text
    assert "Alice" in text and "Duel Ring" in text
    assert "no server" in text.lower()
    assert "checksum is not a signature" in text
    assert "The file names <b>31 Dec 2026</b> as the deadline" in text
    assert "nobody enforces it" in text.lower()
    gap = float(sender_rows[0]["time_s"]) - float(owner_rows[0]["time_s"])
    assert gap < -1.0, "the fixture must make the quick lap faster than the slow one"
    assert f"{-gap:.3f} s quicker than your best" in text
    assert "Where the time differs" in text
    assert "<svg class='duelchart'" in text and "role='img'" in text
    assert "corner " in text and "sender vs you" in text
    assert "add up to that delta" in text
    assert "The trace's own clock ends at" in text
    # the imported file and its unpacked trace live under the state root, never in sessions/
    duel_id = location.rsplit("/", 1)[-1]
    assert (state_root / "duels" / f"{duel_id}.duel.zip").read_bytes() == blob
    assert (state_root / ".cache" / "duels" / duel_id / "laps" / "lap_001.csv").is_file()
    assert not (sessions_dir / f"{duel_id}.duel.zip").exists()
    assert "<script" not in duel.duel_page_body(duel.read_duel(duel_id),
                                                duel.compare_duel(duel.read_duel(duel_id),
                                                                  sessions_dir))
    for name, html in (("duels", home.text), ("export", export_page.text), ("duel", page.text)):
        assert_no_paths(visible_text(html), name)


def test_a_duel_without_a_trace_shows_the_gap_and_says_why_there_is_no_curve(world, client) -> None:
    sessions_dir, _state = world
    owner = _drive(sessions_dir, date_utc="2026-12-01T10:00:00Z", profile=SLOW, laps=2)
    sender = _drive(_sender_pc(sessions_dir), date_utc="2026-12-02T10:00:00Z", profile=QUICK,
                    laps=2)
    lap = int(pb.qualifying(sessions.summary(sender))[0]["number"])
    blob = _duel_bytes(sender, lap, name="", trace=False)
    assert sorted(_members(blob)) == ["duel.json"]
    assert _manifest(blob)["trace"] is None and _manifest(blob)["from"] == {"name": ""}
    response = _import_form(client, blob)
    assert response.status_code == 303
    page = client.get(response.headers["location"]).text
    assert "carries no lap trace" in page
    assert "quicker than your best" in page
    assert "<svg class='duelchart'" not in page
    assert "sender vs you" not in page
    assert "The file names no deadline." in page
    assert "no checksum (there is no trace to check)" in page
    # the raw upload answers JSON with the same id
    raw = client.post("/duels/import?filename=duel.zip", content=blob,
                      headers={"content-type": "application/zip"})
    assert raw.status_code == 200 and raw.json()["ok"] is True
    assert raw.json()["id"] == response.headers["location"].rsplit("/", 1)[-1]


def test_the_curve_and_corners_are_the_app_readers_answer_and_can_use_another_local_lap(
        world, client) -> None:
    sessions_dir, _state = world
    owner = _drive(sessions_dir, date_utc="2026-12-01T10:00:00Z", profile=SLOW, laps=3)
    owner_rows = pb.qualifying(sessions.summary(owner))
    assert len(owner_rows) >= 2
    sender = _drive(_sender_pc(sessions_dir), date_utc="2026-12-02T10:00:00Z", profile=MID,
                    laps=2)
    sender_rows = pb.qualifying(sessions.summary(sender))
    lap = int(sender_rows[0]["number"])
    blob = _duel_bytes(sender, lap, name="Bob", trace=True)
    response = _import_form(client, blob)
    duel_id = response.headers["location"].rsplit("/", 1)[-1]
    stored = duel.read_duel(duel_id)
    comparison = duel.compare_duel(stored, sessions_dir)
    assert comparison.best is not None and comparison.curve is not None
    curve = comparison.curve
    # the gap is the stated lap time against the best local lap
    assert comparison.gap_s == pytest.approx(
        float(sender_rows[0]["time_s"]) - float(comparison.best.time_s), abs=1e-9)
    # the curve is analysis.timeloss.compare(local best, sender): its own total and identity
    local_chart = timeloss.load_chart_laps(comparison.best.folder, [comparison.best.lap])
    local_trace = next(t for t in local_chart.traces if t.number == comparison.best.lap)
    sender_chart = timeloss.load_chart_laps(duel.cache_directory(duel_id), [1])
    sender_trace = next(t for t in sender_chart.traces if t.number == 1)
    expected = timeloss.compare(local_trace, sender_trace)
    assert curve.total_delta_s == pytest.approx(expected.total_delta_s, abs=1e-9)
    assert len(curve.corners) == len(expected.corners) > 0
    add = curve.additivity()
    assert abs(add["residual_partition_s"]) < 1e-6
    assert abs(add["residual_zones_vs_corners_s"]) < 1e-6
    # the page names the largest corner difference with its sign
    top = max(curve.corners, key=lambda corner: abs(corner.tiled_time_lost_s))
    page = client.get(f"/duels/{duel_id}").text
    assert f"corner {top.number}" in page
    assert f"{top.tiled_time_lost_s:+.3f} s" in page
    # another local lap as the reference: the page and the curve follow it
    second = comparison.laps[1]
    other_page = client.get(f"/duels/{duel_id}", params={"against": second.key})
    assert other_page.status_code == 200
    assert f"Your {second.label} as the reference" in other_page.text.replace("&mdash;", "—")
    other = duel.compare_duel(stored, sessions_dir, against_key=second.key)
    assert other.against == second
    second_chart = timeloss.load_chart_laps(second.folder, [second.lap])
    second_trace = next(t for t in second_chart.traces if t.number == second.lap)
    assert other.curve is not None
    assert other.curve.total_delta_s == pytest.approx(
        timeloss.compare(second_trace, sender_trace).total_delta_s, abs=1e-9)
    # an unknown lap name is a sentence, not a silent fallback
    bad = duel.compare_duel(stored, sessions_dir, against_key="not-a-lap")
    assert bad.trace_note and "not one of your" in bad.trace_note


# ------------------------------------------------- 2. the duel never enters the owner's numbers
def test_the_duel_never_enters_the_owners_bests_and_no_drive_byte_changes(world, client) -> None:
    sessions_dir, _state = world
    owner = _drive(sessions_dir, date_utc="2026-12-01T10:00:00Z", profile=SLOW, laps=3)
    friend = _drive(sessions_dir, date_utc="2026-12-01T11:00:00Z", profile=QUICK, laps=3)
    driver.write(friend, "Alice")
    sender = _drive(_sender_pc(sessions_dir), date_utc="2026-12-02T10:00:00Z", profile=QUICK,
                    laps=2)
    before_owner = _tree(owner)
    before_friend = _tree(friend)
    before_bests = [item.as_dict() for item in pb.personal_bests([owner, friend])]
    lap = int(pb.qualifying(sessions.summary(sender))[0]["number"])
    blob = _duel_bytes(sender, lap, name="Bob", trace=True)
    response = _import_form(client, blob)
    assert response.status_code == 303
    duel_id = response.headers["location"].rsplit("/", 1)[-1]
    assert client.get(f"/duels/{duel_id}").status_code == 200
    assert _tree(owner) == before_owner, "reading or comparing a duel wrote into the owner's drive"
    assert _tree(friend) == before_friend, "reading or comparing a duel wrote into a friend's drive"
    assert [item.as_dict() for item in pb.personal_bests([owner, friend])] == before_bests
    for stored in duel.list_duels():
        assert str(stored.path).startswith(str(world[1]))
    assert all(p.name != f"{duel_id}.duel.zip" for p in sessions_dir.iterdir())


def test_the_comparison_uses_only_the_owners_own_laps(world, client) -> None:
    sessions_dir, _state = world
    owner = _drive(sessions_dir, date_utc="2026-12-01T10:00:00Z", profile=SLOW, laps=2)
    alice = _drive(sessions_dir, date_utc="2026-12-01T11:00:00Z", profile=QUICK, laps=2)
    driver.write(alice, "Alice")
    broken = _drive(sessions_dir, date_utc="2026-12-01T12:00:00Z", profile=QUICK, laps=2)
    (broken / "driver.json").write_text("{not json", encoding="utf-8")
    sender = _drive(_sender_pc(sessions_dir), date_utc="2026-12-02T10:00:00Z", profile=MID,
                    laps=2)
    sender_rows = pb.qualifying(sessions.summary(sender))
    owner_rows = pb.qualifying(sessions.summary(owner))
    lap = int(sender_rows[0]["number"])
    blob = _duel_bytes(sender, lap, name="Alice", trace=True)
    response = _import_form(client, blob)
    duel_id = response.headers["location"].rsplit("/", 1)[-1]
    stored = duel.read_duel(duel_id)
    comparison = duel.compare_duel(stored, sessions_dir)
    assert [item.session_id for item in comparison.laps] == [owner.name] * len(owner_rows)
    assert comparison.best is not None and comparison.best.session_id == owner.name
    assert comparison.gap_s == pytest.approx(
        float(sender_rows[0]["time_s"]) - float(owner_rows[0]["time_s"]), abs=1e-9)
    page = client.get(f"/duels/{duel_id}").text
    assert alice.name not in page
    assert broken.name not in page


def test_two_windows_of_one_drive_count_once_the_native_copy_kept(world, client) -> None:
    sessions_dir, _state = world
    native = _drive(sessions_dir, date_utc="2026-11-29T20:00:22Z", profile=SLOW, laps=2,
                    source="native_ams2")
    twin = sessions_dir / f"{native.name}-2"
    shutil.copytree(native, twin)
    meta = json.loads((twin / "session.json").read_text(encoding="utf-8"))
    meta["source"] = "simhub"
    meta["date_utc"] = "2026-11-29T20:00:26Z"
    (twin / "session.json").write_text(json.dumps(meta), encoding="utf-8")
    channels = json.loads((twin / "channels.json").read_text(encoding="utf-8"))
    channels["source"] = "simhub"
    channels.pop("lap_valid", None)
    (twin / "channels.json").write_text(json.dumps(channels), encoding="utf-8")
    _fresh()
    laps = duel.owner_laps(("F-HIT G1", "Duel Ring", "GP"), sessions_dir)
    assert laps and {item.session_id for item in laps} == {native.name}, (
        "one drive recorded by two windows must count as one, the native copy kept")
    # a duel from another driver still compares with those owner laps only
    sender = _drive(_sender_pc(sessions_dir), date_utc="2026-12-02T10:00:00Z", profile=QUICK,
                    laps=2)
    lap = int(pb.qualifying(sessions.summary(sender))[0]["number"])
    blob = _duel_bytes(sender, lap, trace=True)
    response = _import_form(client, blob)
    comparison = duel.compare_duel(duel.read_duel(response.headers["location"].rsplit("/", 1)[-1]),
                                   sessions_dir)
    assert comparison.laps and all(item.session_id == native.name for item in comparison.laps)


# ------------------------------------------------------------------- 3. bad files and refusals
def test_bad_files_are_sentences_and_leave_nothing_behind(world, client) -> None:
    sessions_dir, state_root = world
    sender = _drive(_sender_pc(sessions_dir), date_utc="2026-12-02T10:00:00Z", profile=QUICK,
                    laps=2)
    lap = int(pb.qualifying(sessions.summary(sender))[0]["number"])
    good = _duel_bytes(sender, lap, name="Alice", trace=True)
    good_manifest = _manifest(good)
    good_trace = _members(good)["lap.csv"]

    def wrong_manifest(**changes) -> bytes:
        manifest = json.loads(json.dumps(good_manifest))
        for key, value in changes.items():
            if key.startswith("lap_"):
                manifest["lap"][key[4:]] = value
            elif key.startswith("trace_"):
                manifest["trace"][key[6:]] = value
            else:
                manifest[key] = value
        return _repack(manifest, good_trace)

    cases: list[tuple[bytes, str]] = [
        (b"", "empty"),
        (b"not a zip at all", "not a duel file"),
        (_repack({"format": "sim-coach-duel/1"}), "names no car"),
        (_repack({**good_manifest, "format": "sim-coach-duel/9"}), "format"),
        (_repack({key: value for key, value in json.loads(json.dumps(good_manifest)).items()
                  if key != "format"}), "no duel format tag"),
        (wrong_manifest(car=""), "names no car"),
        (wrong_manifest(lap_number=0), "lap number"),
        (wrong_manifest(lap_time_s=-1), "lap time"),
        (wrong_manifest(deadline="31-12-2026"), "deadline is not a date"),
        (wrong_manifest(deadline="2026-02-30"), "deadline is not a real date"),
        (wrong_manifest(**{"from": {"name": "x" * 61}}), "driver name"),
        (_repack(good_manifest, None), "trace is not inside the file"),
        (wrong_manifest(trace_sha256="0" * 64), "own checksum"),
        (wrong_manifest(trace_bytes=int(good_manifest["trace"]["bytes"]) + 5), "cut off or changed"),
    ]
    # a zip whose trace bytes were changed on the way: the zip's own check fails when it is read
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zipped:
        zipped.writestr("duel.json", json.dumps(good_manifest, indent=1).encode("utf-8"))
        stored_info = zipfile.ZipInfo("lap.csv")
        stored_info.compress_type = zipfile.ZIP_STORED
        zipped.writestr(stored_info, good_trace)
    damaged = bytearray(buffer.getvalue())
    at = damaged.find(b"t_s,lap_dist_m")
    assert at > 0
    damaged[at] = ord("T")
    cases.append((bytes(damaged), "damaged"))
    # a zip without a description
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zipped:
        zipped.writestr("something.txt", b"x")
    cases.append((buffer.getvalue(), "no duel description"))
    # a zip whose description is not JSON
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zipped:
        zipped.writestr("duel.json", b"{not json")
    cases.append((buffer.getvalue(), "not JSON"))
    # a zip with a path that leaves its folder
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zipped:
        zipped.writestr("../escape.txt", b"x")
        zipped.writestr("duel.json", json.dumps(good_manifest).encode())
    cases.append((buffer.getvalue(), "leaves its own folder"))
    for blob, expected in cases:
        response = client.post("/duels/import?filename=bad.zip", content=blob,
                               headers={"content-type": "application/zip"})
        assert response.status_code in (400, 409, 413), (expected, response.status_code,
                                                         response.text)
        detail = response.json()["detail"]
        assert expected.lower() in detail.lower(), (expected, detail)
        assert "nothing was imported" in detail
        # the page's own form shows the same sentence in context
        form = _import_form(client, blob, name="bad.zip")
        assert form.status_code in (400, 409, 413)
        assert expected.lower() in form.text.lower()
        assert _imported_ids() == []
        folder = state_root / "duels"
        assert not folder.exists() or not any(folder.iterdir())


def test_a_trace_whose_clock_disagrees_with_the_stated_lap_time_is_refused(world, client) -> None:
    sessions_dir, _state = world
    sender = _drive(_sender_pc(sessions_dir), date_utc="2026-12-02T10:00:00Z", profile=QUICK,
                    laps=2)
    lap = int(pb.qualifying(sessions.summary(sender))[0]["number"])
    blob = _duel_bytes(sender, lap, trace=True)
    manifest = _manifest(blob)
    trace = _members(blob)["lap.csv"]
    # the trace still matches its checksum; only the lap time in the description was cut
    manifest["lap"]["time_s"] = float(manifest["lap"]["time_s"]) - 5.0
    forged = _repack(manifest, trace)
    response = client.post("/duels/import?filename=forged.zip", content=forged,
                           headers={"content-type": "application/zip"})
    assert response.status_code == 400
    detail = response.json()["detail"]
    assert "trace's own clock" in detail and "not that lap" in detail
    assert "nothing was imported" in detail
    assert _imported_ids() == []
    assert not (state_root_of(world) / ".cache" / "duels").exists() or not any(
        (state_root_of(world) / ".cache" / "duels").iterdir())


def state_root_of(world) -> Path:
    return world[1]


def test_an_oversize_file_is_refused_before_anything_is_read(world, client, monkeypatch) -> None:
    monkeypatch.setattr(duel, "MAX_DUEL_BYTES", 512)
    response = client.post("/duels/import?filename=big.zip", content=b"x" * 2048,
                           headers={"content-type": "application/zip"})
    assert response.status_code == 413
    assert "larger than" in response.json()["detail"] and "nothing was imported" in (
        response.json()["detail"])
    assert _imported_ids() == []
    form = _import_form(client, b"x" * 2048)
    assert form.status_code == 413 and "larger than" in form.text


def test_importing_twice_is_one_duel_and_forget_removes_both_paths(world, client) -> None:
    sessions_dir, state_root = world
    owner = _drive(sessions_dir, date_utc="2026-12-01T10:00:00Z", profile=SLOW, laps=2)
    sender = _drive(_sender_pc(sessions_dir), date_utc="2026-12-02T10:00:00Z", profile=QUICK,
                    laps=2)
    lap = int(pb.qualifying(sessions.summary(sender))[0]["number"])
    blob = _duel_bytes(sender, lap, name="Alice", trace=True)
    first = _import_form(client, blob)
    second = _import_form(client, blob)
    assert first.status_code == second.status_code == 303
    assert first.headers["location"] == second.headers["location"]
    duel_id = first.headers["location"].rsplit("/", 1)[-1]
    assert _imported_ids() == [duel_id]
    assert len(list((state_root / "duels").glob("*"))) == 1
    listing = client.get("/duels").text
    assert listing.count(f"href='/duels/{duel_id}'") == 1
    assert "Alice" in listing and "Duel Ring" in listing
    # forget: the file and the unpacked trace go; the page says so
    removed = client.post(f"/duels/{duel_id}/remove", follow_redirects=False)
    assert removed.status_code == 303 and removed.headers["location"].startswith("/duels?message=")
    assert _imported_ids() == []
    assert not (state_root / "duels" / f"{duel_id}.duel.zip").exists()
    assert not (state_root / ".cache" / "duels" / duel_id).exists()
    assert "No duel file has been opened on this PC yet." in client.get("/duels").text
    gone = client.get(f"/duels/{duel_id}")
    assert gone.status_code == 404 and "there is no duel with that name" in gone.text
    # a bad id is a sentence too, never a path
    bad = client.get("/duels/../../etc")
    assert bad.status_code in (404, 400)
    assert client.post("/duels/zzzz/remove").status_code == 404


def test_export_refuses_a_lap_that_is_not_a_whole_valid_timed_lap(world, client) -> None:
    sessions_dir, _state = world
    folder = _drive(sessions_dir, date_utc="2026-12-01T10:00:00Z", profile=QUICK, laps=3,
                    spin_lap=1)
    rows = pb.qualifying(sessions.summary(folder))
    assert rows and 1 not in {int(row["number"]) for row in rows}
    page = client.get(f"/session/{folder.name}/duel")
    assert page.status_code == 200 and "Export the duel file" in page.text
    for lap, expected in ((1, "not a whole, valid timed lap"),
                          (99, "not a whole, valid timed lap")):
        response = client.get(f"/session/{folder.name}/duel/download", params={"lap": lap},
                              follow_redirects=False)
        assert response.status_code == 303
        back = client.get(response.headers["location"])
        assert expected in back.text and "nothing was made" in back.text
    # bad deadline and bad name
    good_lap = int(rows[0]["number"])
    for params, expected in (
            ({"lap": good_lap, "deadline": "2026-02-30"}, "not a real date"),
            ({"lap": good_lap, "deadline": "31/12/2026"}, "not a date written as YYYY-MM-DD"),
            ({"lap": good_lap, "name": "x" * 61}, "driver name")):
        response = client.get(f"/session/{folder.name}/duel/download", params=params,
                              follow_redirects=False)
        assert response.status_code == 303
        assert expected in client.get(response.headers["location"]).text
    # no lap at all, and a lap with no file
    response = client.get(f"/session/{folder.name}/duel/download", follow_redirects=False)
    assert response.status_code == 303 and "no lap was chosen" in client.get(
        response.headers["location"]).text
    # a drive with no qualifying lap says so instead of offering a form
    bare = _drive(sessions_dir, date_utc="2026-12-03T10:00:00Z", profile=QUICK, laps=1,
                  spin_lap=1)
    if not pb.qualifying(sessions.summary(bare)):
        page = client.get(f"/session/{bare.name}/duel").text
        assert "no whole, valid timed lap to send" in page
        assert "Export the duel file" not in page


def test_another_track_or_car_is_a_sentence_and_the_file_is_still_described(world, client) -> None:
    sessions_dir, _state = world
    owner = _drive(sessions_dir, date_utc="2026-12-01T10:00:00Z", profile=SLOW, laps=2)
    sender = _drive(_sender_pc(sessions_dir), date_utc="2026-12-02T10:00:00Z", profile=QUICK,
                    laps=2, track=OTHER)
    lap = int(pb.qualifying(sessions.summary(sender))[0]["number"])
    blob = _duel_bytes(sender, lap, name="Carol", trace=True)
    response = _import_form(client, blob)
    duel_id = response.headers["location"].rsplit("/", 1)[-1]
    page = client.get(f"/duels/{duel_id}").text
    assert "Carol" in page and "Other Ring" in page
    assert "You have no whole, valid timed lap of this car, track and layout on this PC yet" in page
    assert "slower than your best" not in page and "quicker than your best" not in page
    assert "<svg class='duelchart'" not in page
    assert "no whole, valid timed lap of this car, track and layout on this PC to compare" in page
    # same track, another car: same sentence
    other_car = _drive(_sender_pc(sessions_dir), date_utc="2026-12-02T11:00:00Z", profile=QUICK,
                       laps=2)
    car_lap = int(pb.qualifying(sessions.summary(other_car))[0]["number"])
    blob2 = _duel_bytes(other_car, car_lap, name="Dan", trace=True)
    manifest = _manifest(blob2)
    manifest["car"] = "Another Car"
    response2 = _import_form(client, _repack(manifest, _members(blob2)["lap.csv"]))
    page2 = client.get(response2.headers["location"]).text
    assert "You have no whole, valid timed lap" in page2


def test_a_friends_named_drive_carries_its_name_unless_changed(world, client) -> None:
    sessions_dir, _state = world
    friend = _drive(sessions_dir, date_utc="2026-12-01T11:00:00Z", profile=QUICK, laps=2)
    driver.write(friend, "Alice")
    page = client.get(f"/session/{friend.name}/duel").text
    assert "This drive is named Alice" in page
    assert "value='Alice'" in page
    lap = int(pb.qualifying(sessions.summary(friend))[0]["number"])
    named = _export(client, friend, lap=lap, name="Alice", trace=False)
    assert _manifest(named)["from"]["name"] == "Alice"
    anonymous = _export(client, friend, lap=lap, name="", trace=False)
    assert _manifest(anonymous)["from"]["name"] == ""
    owner = _drive(sessions_dir, date_utc="2026-12-01T10:00:00Z", profile=SLOW, laps=2)
    owner_page = client.get(f"/session/{owner.name}/duel").text
    assert "This drive has no driver name" in owner_page


# ---------------------------------------------------------------------------- 4. the switch
def test_the_switch_off_stops_everything_and_the_settings_file_round_trips(world, client) -> None:
    sessions_dir, state_root = world
    owner = _drive(sessions_dir, date_utc="2026-12-01T10:00:00Z", profile=SLOW, laps=2)
    sender = _drive(_sender_pc(sessions_dir), date_utc="2026-12-02T10:00:00Z", profile=QUICK,
                    laps=2)
    lap = int(pb.qualifying(sessions.summary(sender))[0]["number"])
    blob = _duel_bytes(sender, lap, name="Alice", trace=True)
    duel_id = _import_form(client, blob).headers["location"].rsplit("/", 1)[-1]
    assert duel.enabled() is True and (state_root / "duel-settings.json").is_file() is False
    # the session page links to the duel page while it is on
    assert f"/session/{owner.name}/duel" in client.get(f"/session/{owner.name}").text
    # switch off through the page's own form
    response = client.post("/api/duels/settings", data={"enabled": "0"}, follow_redirects=False)
    assert response.status_code == 303 and response.headers["location"].startswith("/duels?message=")
    saved = json.loads((state_root / "duel-settings.json").read_text(encoding="utf-8"))
    assert saved == {"v": duel.SETTINGS_VERSION, "enabled": False}
    assert duel.enabled() is False
    assert "Duels by file are switched off." in client.get("/duels").text
    assert f"/session/{owner.name}/duel" not in client.get(f"/session/{owner.name}").text
    off_export = client.get(f"/session/{owner.name}/duel").text
    assert "Duels by file are switched off" in off_export and "Export the duel file" not in off_export
    refused = client.get(f"/session/{owner.name}/duel/download", params={"lap": 2},
                         follow_redirects=False)
    assert refused.status_code == 303
    assert "switched off" in client.get(refused.headers["location"]).text
    imported = client.post("/duels/import?filename=x.zip", content=blob,
                           headers={"content-type": "application/zip"})
    assert imported.status_code == 409 and "switched off" in imported.json()["detail"]
    assert "switched off" in client.get(f"/duels/{duel_id}").text
    # the kept file is still on disk while off
    assert (state_root / "duels" / f"{duel_id}.duel.zip").is_file()
    # switch on again, JSON this time
    on = client.post("/api/duels/settings", json={"enabled": True})
    assert on.status_code == 200 and on.json() == {"enabled": True, "problem": None}
    assert duel.enabled() is True
    assert client.get(f"/duels/{duel_id}").status_code == 200
    # a body that is not a settings object, or a switch that is not a flag, is a 400 sentence
    assert client.post("/api/duels/settings", json=["on"]).status_code == 400
    assert client.post("/api/duels/settings", json={"enabled": 7}).status_code == 400
    assert client.post("/api/duels/settings", content=b"{}",
                       headers={"content-type": "text/plain"}).status_code == 415
    # a damaged settings file is said, never silently read as on or off
    (state_root / "duel-settings.json").write_text("{not json", encoding="utf-8")
    page = client.get("/duels").text
    assert "duel settings file is damaged" in page
    (state_root / "duel-settings.json").write_text(json.dumps({"v": 99, "enabled": False}),
                                                   encoding="utf-8")
    page = client.get("/duels").text
    assert "version 99" in page and "this build reads version 1" in page


# ------------------------------------------------------------------ 5. pages: no net, no asset
def test_no_duel_page_reaches_the_network_and_none_carries_an_external_asset(world, client,
                                                                              monkeypatch) -> None:
    sessions_dir, _state = world

    def refuse(request, timeout=None):
        url = request.full_url if hasattr(request, "full_url") else str(request)
        raise AssertionError(f"a duel page reached the network: {url}")

    monkeypatch.setattr("urllib.request.urlopen", refuse)
    owner = _drive(sessions_dir, date_utc="2026-12-01T10:00:00Z", profile=SLOW, laps=2)
    sender = _drive(_sender_pc(sessions_dir), date_utc="2026-12-02T10:00:00Z", profile=QUICK,
                    laps=2)
    lap = int(pb.qualifying(sessions.summary(sender))[0]["number"])
    blob = _duel_bytes(sender, lap, name="Alice", trace=True)
    duel_id = _import_form(client, blob).headers["location"].rsplit("/", 1)[-1]
    pages = {
        "/duels": client.get("/duels").text,
        f"/session/{owner.name}/duel": client.get(f"/session/{owner.name}/duel").text,
        f"/duels/{duel_id}": client.get(f"/duels/{duel_id}").text,
        "/history": client.get("/history").text,
        f"/session/{owner.name}": client.get(f"/session/{owner.name}").text,
    }
    external = re.compile(
        r'(?:src|href|action|poster|srcset)\s*=\s*["\']\s*(?:https?:)?//'
        r'|url\(\s*["\']?\s*(?:https?:)?//|@import\s+["\']?(?:https?:)?//', re.I)
    for name, html in pages.items():
        assert len(html) > 100, name
        assert external.search(html) is None, f"{name} carries an external asset"
        assert "http://" not in html.replace("http://www.w3.org/", ""), name
        assert "https://" not in html, name
        assert_no_paths(visible_text(html), name)
    # the three colour modes, the motion control and the 375 px viewport meta are the app frame's
    for name in ("/duels", f"/duels/{duel_id}", f"/session/{owner.name}/duel"):
        html = client.get(name).text
        assert "theme-dark" in html and "data-motion" in html
        assert 'aria-label="colour mode"' in html
    # 375 px: the duel styles narrow the tables and the controls at phone width, and every wide
    # table sits in a box that can scroll instead of pushing the page sideways
    body = duel.duels_body()
    assert "@media (max-width: 600px)" in body
    assert ".duelwrap { overflow-x: auto; }" in body
    assert "max-width: 100%" in body
    # every control has a name: label for its input, or the button's own words
    home = client.get("/duels").text
    assert "<label for='duelfile'>Duel file</label>" in home
    export = client.get(f"/session/{owner.name}/duel").text
    for label in ("duellap", "duelname", "dueldeadline"):
        assert f"<label for='{label}'>" in export
    assert "include the lap's trace" in export


def test_a_trace_without_positions_still_compares_and_says_the_line_is_not_shown(world, client) -> None:
    sessions_dir, _state = world
    owner = _drive(sessions_dir, date_utc="2026-12-01T10:00:00Z", profile=SLOW, laps=2)
    sender = _drive(_sender_pc(sessions_dir), date_utc="2026-12-02T10:00:00Z", profile=QUICK,
                    laps=2)
    lap = int(pb.qualifying(sessions.summary(sender))[0]["number"])
    blob = _duel_bytes(sender, lap, name="SimHub sender", trace=True)
    manifest = _manifest(blob)
    raw = _members(blob)["lap.csv"].decode("utf-8")
    rows = list(csv.reader(io.StringIO(raw)))
    drop = [index for index, name in enumerate(rows[0]) if name in ("x_m", "z_m")]
    trimmed = "\r\n".join(",".join(cell for index, cell in enumerate(row) if index not in drop)
                          for row in rows) + "\r\n"
    trace = trimmed.encode("utf-8")
    manifest["trace"].update({"bytes": len(trace), "rows": len(rows) - 1,
                              "sha256": hashlib.sha256(trace).hexdigest(),
                              "columns": [name for index, name in enumerate(rows[0])
                                          if index not in drop]})
    response = _import_form(client, _repack(manifest, trace))
    assert response.status_code == 303
    page = client.get(response.headers["location"]).text
    assert "slower than your best" in page or "quicker than your best" in page
    assert "The traces carry no positions" in page
    assert "<svg class='duelchart'" in page


def test_a_passed_deadline_is_stated_and_still_not_enforced(world, client) -> None:
    sessions_dir, _state = world
    owner = _drive(sessions_dir, date_utc="2026-12-01T10:00:00Z", profile=SLOW, laps=2)
    sender = _drive(_sender_pc(sessions_dir), date_utc="2026-12-02T10:00:00Z", profile=QUICK,
                    laps=2)
    lap = int(pb.qualifying(sessions.summary(sender))[0]["number"])
    blob = _duel_bytes(sender, lap, name="Alice", trace=False, deadline="2020-01-01")
    response = _import_form(client, blob)
    page = client.get(response.headers["location"]).text
    assert "The file names <b>1 Jan 2020</b> as the deadline" in page
    assert "That date has passed." in page
    assert "Nobody enforces it" in page


def test_another_website_cannot_import_a_duel_or_flip_the_switch(world, client) -> None:
    """The app's own middleware refuses a changing request from another site (403, nothing done)."""
    sessions_dir, state_root = world
    sender = _drive(_sender_pc(sessions_dir), date_utc="2026-12-02T10:00:00Z", profile=QUICK,
                    laps=2)
    lap = int(pb.qualifying(sessions.summary(sender))[0]["number"])
    blob = _duel_bytes(sender, lap, name="Alice", trace=False)
    before = state_root / "duel-settings.json"
    for headers in ({"Origin": "https://evil.example", "Sec-Fetch-Site": "cross-site"},
                    {"Sec-Fetch-Site": "cross-site"}):
        answer = client.post("/duels/import?filename=x.zip", content=blob, headers=headers)
        assert answer.status_code == 403 and "only Sim Coach's own page" in answer.json()["detail"]
        answer = client.post("/api/duels/settings", json={"enabled": False}, headers=headers)
        assert answer.status_code == 403 and "only Sim Coach's own page" in answer.json()["detail"]
        answer = client.post("/duels/abc/remove", headers=headers)
        assert answer.status_code == 403
    assert _imported_ids() == [] and not before.exists()


# ---------------------------------------------------------------------------- 6. backup
def test_backup_carries_the_duel_switch_and_the_imported_duels(world, client) -> None:
    sessions_dir, state_root = world
    owner = _drive(sessions_dir, date_utc="2026-12-01T10:00:00Z", profile=SLOW, laps=2)
    sender = _drive(_sender_pc(sessions_dir), date_utc="2026-12-02T10:00:00Z", profile=QUICK,
                    laps=2)
    lap = int(pb.qualifying(sessions.summary(sender))[0]["number"])
    blob = _duel_bytes(sender, lap, name="Alice", trace=True)
    duel_id = _import_form(client, blob).headers["location"].rsplit("/", 1)[-1]
    client.post("/api/duels/settings", json={"enabled": False})
    archive = backup.backup_everything(sessions_dir, state_root,
                                       out_dir=state_root / "backups", name="duel-backup")
    listed = backup.verify_backup(archive["path"])
    assert listed["ok"], listed
    import zipfile as _zip

    with _zip.ZipFile(archive["path"]) as zipped:
        names = set(zipped.namelist())
    # the manifest lists logical paths; the archive carries them under their paths
    assert any(name.endswith("duel-settings.json") for name in names), sorted(names)[:20]
    assert any(name.endswith(f"duels/{duel_id}.duel.zip") for name in names)
    # restore into a fresh folder: the duel and the switch come back
    target_state = state_root.parent / "restored"
    target_state.mkdir()
    restored = backup.restore_backup(archive["path"], target_state / "sessions", target_state,
                                     exports_dir=target_state / "exports")
    assert restored["ok"] is True, restored
    assert (target_state / "duels" / f"{duel_id}.duel.zip").read_bytes() == blob
    settings = json.loads((target_state / "duel-settings.json").read_text(encoding="utf-8"))
    assert settings["enabled"] is False


# ------------------------------------------------------------------ 7. the real 12 Dec drive
@NEEDS_REAL
def test_the_real_nurburgring_lap_round_trip(world, client, monkeypatch) -> None:
    sessions_dir, state_root = world
    copy = sessions_dir / REAL.name
    shutil.copytree(REAL, copy)
    _fresh()
    answer = sessions.summary(copy)
    rows = pb.qualifying(answer)
    by_number = {int(row["number"]): float(row["time_s"]) for row in rows}
    assert 2 in by_number and 5 in by_number
    blob = _export(client, copy, lap=5, name="Alice", trace=True, deadline="2026-12-31")
    manifest = _manifest(blob)
    assert manifest["lap"]["time_s"] == pytest.approx(by_number[5], abs=1e-6)
    assert manifest["trace"]["rows"] == 17075, manifest["trace"]
    assert manifest["trace"]["bytes"] == 2307239, manifest["trace"]
    assert 700_000 < len(blob) < 1_000_000, len(blob)
    response = _import_form(client, blob, name="real-duel.zip")
    assert response.status_code == 303
    duel_id = response.headers["location"].rsplit("/", 1)[-1]
    stored = duel.read_duel(duel_id)
    comparison = duel.compare_duel(stored, sessions_dir)
    assert [item.lap for item in comparison.laps] == sorted(by_number)[:len(comparison.laps)]
    assert comparison.best is not None and comparison.best.lap == 2
    assert comparison.gap_s == pytest.approx(by_number[5] - by_number[2], abs=0.002)
    assert comparison.gap_s == pytest.approx(2.225, abs=0.002)
    assert comparison.trace_clock_s is not None
    assert abs(comparison.trace_agreement_s or 0.0) < 0.1
    curve = comparison.curve
    assert curve is not None and len(curve.corners) > 40
    assert abs(curve.total_delta_s - comparison.gap_s) < 0.1
    assert abs(curve.additivity()["residual_partition_s"]) < 1e-6
    page = client.get(f"/duels/{duel_id}").text
    assert "slower than your best" in page and "Nurburgring_2020" in page
    assert "<svg class='duelchart'" in page
    assert_no_paths(visible_text(page), "the real duel page")
    # the same lap against itself: the gap is zero and the identity still holds
    assert_self = duel.compare_duel(stored, sessions_dir, against_key=f"{copy.name}:5")
    assert assert_self.gap_s == pytest.approx(by_number[5] - by_number[2], abs=0.002)
    assert assert_self.curve is not None
    assert abs(assert_self.curve.total_delta_s) < 0.05


@NEEDS_REAL
def test_exporting_the_real_lap_twice_with_one_clock_is_the_same_bytes(world, client) -> None:
    sessions_dir, _state = world
    copy = sessions_dir / REAL.name
    shutil.copytree(REAL, copy)
    _fresh()
    answer = sessions.summary(copy)
    stamp = datetime(2026, 12, 20, 12, 0, 0, tzinfo=timezone.utc)
    first = duel.build_duel(copy, 5, name="Alice", include_trace=True, deadline="2026-12-31",
                            now=stamp, summary=answer)
    second = duel.build_duel(copy, 5, name="Alice", include_trace=True, deadline="2026-12-31",
                             now=stamp, summary=answer)
    assert first[0] == second[0] and first[1] == second[1]
    assert first[1].startswith("simcoach-duel-nurburgring-2020-nordschleife-2025-24hr-lap-5-")
