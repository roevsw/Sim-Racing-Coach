"""G17 — the Import button: a session zip made by Export (or shared) joins History, or is refused.

What is pinned here, in the driver's own words (FIX-LIST-2 G17):

* the control is on the page it belongs to — one Import button on `/` and History, the browser's own
  file picker behind it, the answer drawn in the page and **never** in `confirm()`/`alert()`/`prompt()`
  (the driver's browser pane refuses those silently, L10);
* a file that is not a zip, a zip that is not a Sim Coach export, and a **damaged** export are each
  refused with one sentence and **nothing is written into `sessions/`** — the staging copy is removed
  again, so a refused import leaves no trace;
* a session whose name is already in the sessions folder is refused (409) and the session already there is
  byte-for-byte unchanged;
* **export → delete → import** gives the session back: the same files with the same bytes, the same
  lap types and validity on History (`core.session.summary`), and the same four tabs on
  `/session/<id>` — tried on a synthetic session and on the real Imola SimHub drive in `.scratch/`,
  the one with the four invalid laps (1, 2, 6, 7).
* **a converted drive's Export can be Imported back** (the defect the rig found on 2026-12-06 and
  this release had to fix): a drive v0.3.25+ converted has no `raw.csv.gz` — the lap record *is* the
  recording — and the importer used to refuse exactly that shape. The round trip is proved on a copy
  of the real 11:34 Nordschleife drive that has been **converted here**, and the four tabs must read
  the same sentences on both sides (`test_a_converted_drives_export_can_be_imported_back`).

The real recording is an input only: it is exported into `tmp_path`, never changed.
"""

from __future__ import annotations

import hashlib
import io
import json
import zipfile
from pathlib import Path

import pytest
from real_drives import drive, needs

import real_drives as rd

from core import serve
from core.session import is_drive, list_session_folders, summary
from ingest import convert
from ingest.export import export_session
from ingest.synthetic import SyntheticTrack, write_session
from installer import script_check
from laps.columns import lap_files

REPO = Path(__file__).resolve().parents[1]

#: The real drive the driver importer test names: native Imola / SimHub, 4 invalid laps (1, 2, 6, 7).
IMOLA_SIMHUB = drive("2026-11-30_0014_ams2_imolaams2_formula-hitech-gen1-model3-2")

#: The real drive the converted round trip is proved on: 4 clean laps, text lap files **and** its
#: stream, so `ingest.convert` has both halves to prove and the converted copy is the shape the rig's
#: own converted drives are in (a lap record per lap, no stream).
CONVERTIBLE = drive("2026-11-29_1134_ams2_nurburgring-2020_formula-hitech-gen1-model3")

TABS = ("report", "graphs", "lines", "session")


# ---------------------------------------------------------------------------------------- helpers
def _client(monkeypatch, tmp_path: Path):
    """A test client whose `sessions/` and staging live in `tmp_path`, never in the checkout."""
    from fastapi.testclient import TestClient

    import core.serve as serve

    sessions = tmp_path / "sessions"
    sessions.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(serve, "SESSIONS_DIR", sessions)
    monkeypatch.setattr(serve, "IMPORT_STAGING", tmp_path / "staging")
    return TestClient(serve.app), sessions


def _tree(folder: Path) -> dict[str, str]:
    """Every file under `folder` and its sha256 — what "the same session" has to mean."""
    return {path.relative_to(folder).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(folder.rglob("*")) if path.is_file()}


def _small_session(base: Path) -> Path:
    """A two-lap synthetic session: small, fast, and a real session folder in every other way."""
    return write_session(base / "sessions", SyntheticTrack("Import Ring", "GP", 4_300.0, 5,
                                                          corners=10), laps=2)


def _lap_facts(folder: Path) -> list[tuple]:
    """`(number, type, valid)` per lap from the same authority History and the Report read."""
    return [(lap["number"], lap["type"], lap["valid"]) for lap in summary(folder)["lap_details"]]


def _recorded_invalid(folder: Path) -> list[int]:
    """The laps the drive's own `session.json` records as invalid (G19: the drive's own answer)."""
    meta = json.loads((folder / "session.json").read_text(encoding="utf-8-sig"))
    return sorted(int(lap["number"]) for lap in meta.get("laps") or [] if not lap.get("valid"))


def _corrupt_member_bytes(archive: Path, victim_suffix: str) -> bytes:
    """The archive with one byte of one member's stored data flipped: a whole zip, a bad checksum."""
    raw = bytearray(archive.read_bytes())
    with zipfile.ZipFile(archive) as zipped:
        info = next(item for item in zipped.infolist() if item.filename.endswith(victim_suffix))
    start = info.header_offset + 30 + len(info.filename.encode()) + len(info.extra)
    raw[start + 4] ^= 0xFF                     # inside the member's data, past its local header
    return bytes(raw)


# ------------------------------------------------------------------------------ the page control
def test_the_import_control_is_on_the_page_and_uses_no_native_dialog(monkeypatch, tmp_path) -> None:
    client, sessions = _client(monkeypatch, tmp_path)
    src = _small_session(tmp_path)
    assert src.parent == sessions
    for url in ("/", "/history"):
        page = client.get(url).text
        assert 'id="importsession"' in page, f"{url} has no Import button"
        assert 'id="importfile"' in page and 'type="file"' in page, f"{url} has no file picker"
        assert 'accept=".zip' in page, "the picker must be limited to zips"
        assert "/api/sessions/import" in page, f"{url} never calls the import endpoint"
        scripts, problems = script_check.split_scripts(page, url)
        assert scripts, "the page lost its script"
        assert problems == [], [str(problem) for problem in problems]
    # the session page keeps its own four tabs; the import control is a History/this-run thing
    assert 'id="importsession"' not in client.get(f"/session/{src.name}").text


# ------------------------------------------------------------------------------- the refusals
def test_import_refuses_a_file_that_is_not_a_zip(monkeypatch, tmp_path) -> None:
    client, sessions = _client(monkeypatch, tmp_path)
    before = _tree(sessions)
    answer = client.post("/api/sessions/import", content=b"this is a text file, not a session",
                         params={"filename": "holiday-photo.zip"})
    assert answer.status_code == 400
    assert "not a zip" in answer.json()["detail"]
    assert "holiday-photo.zip" in answer.json()["detail"], "the sentence names the file the driver picked"
    assert _tree(sessions) == before, "a refusal must not touch sessions/"
    assert not any((tmp_path / "staging").glob("**/*.zip")), "the upload was left behind"


def test_import_refuses_a_zip_that_is_not_a_sim_coach_export(monkeypatch, tmp_path) -> None:
    client, sessions = _client(monkeypatch, tmp_path)
    before = _tree(sessions)

    stranger = io.BytesIO()
    with zipfile.ZipFile(stranger, "w") as zipped:
        zipped.writestr("readme.txt", "hello")
        zipped.writestr("photos/a.jpg", b"\xff\xd8\xff")
    answer = client.post("/api/sessions/import", content=stranger.getvalue(),
                         params={"filename": "someone-elses.zip"})
    assert answer.status_code == 400
    assert "not a Sim Coach export" in answer.json()["detail"]
    assert "session.json" in answer.json()["detail"]

    # a session.json that Sim Coach never wrote: no format_version
    forged = io.BytesIO()
    with zipfile.ZipFile(forged, "w") as zipped:
        zipped.writestr("looking-like-a-session/session.json", '{"track": "Monza"}')
        zipped.writestr("looking-like-a-session/raw.csv.gz", b"\x1f\x8b\x08\x00")
    answer = client.post("/api/sessions/import", content=forged.getvalue(),
                         params={"filename": "forged.zip"})
    assert answer.status_code == 400
    assert "format_version" in answer.json()["detail"]
    assert _tree(sessions) == before


def test_import_refuses_an_archive_that_would_write_outside_the_session(monkeypatch, tmp_path) -> None:
    client, sessions = _client(monkeypatch, tmp_path)
    slip = io.BytesIO()
    with zipfile.ZipFile(slip, "w") as zipped:
        zipped.writestr("a-session/session.json", "{}")
        zipped.writestr("a-session/../../escaped.txt", "outside")
    answer = client.post("/api/sessions/import", content=slip.getvalue(),
                         params={"filename": "slip.zip"})
    assert answer.status_code == 400
    assert "outside the session folder" in answer.json()["detail"]
    assert not (tmp_path / "escaped.txt").exists()
    assert list(sessions.iterdir()) == []


def test_import_refuses_a_damaged_export(monkeypatch, tmp_path) -> None:
    import shutil

    client, sessions = _client(monkeypatch, tmp_path)
    src = _small_session(tmp_path)
    good = tmp_path / "exports" / f"{src.name}.zip"
    export_session(src, tmp_path / "exports")
    shutil.move(str(src), str(tmp_path / "moved-away"))     # the name is free: only the damage counts
    before = _tree(sessions)

    # (a) a whole zip whose member data no longer matches its checksum: damaged, not foreign
    checksum = _corrupt_member_bytes(good, "session.json")
    answer = client.post("/api/sessions/import", content=checksum, params={"filename": "half-copy.zip"})
    assert answer.status_code == 400
    assert "damaged" in answer.json()["detail"], answer.json()["detail"]

    # (b) an export whose recording was replaced by rubbish: the CRC is fine, the gzip is not
    broken = io.BytesIO()
    with zipfile.ZipFile(good) as zipped:
        with zipfile.ZipFile(broken, "w") as out:
            for info in zipped.infolist():
                payload = zipped.read(info)
                if info.filename.endswith("raw.csv.gz"):
                    payload = b"not a gzip stream at all"
                out.writestr(info, payload)
    answer = client.post("/api/sessions/import", content=broken.getvalue(),
                         params={"filename": "damaged-raw.zip"})
    assert answer.status_code == 400
    assert "raw.csv.gz" in answer.json()["detail"]
    assert _tree(sessions) == before, "neither damaged copy reached sessions/"
    assert not any((tmp_path / "staging").glob("**/*.zip")), "no staging copy survived a refusal"


def test_import_never_overwrites_a_session_of_the_same_name(monkeypatch, tmp_path) -> None:
    client, sessions = _client(monkeypatch, tmp_path)
    src = _small_session(tmp_path)
    export_session(src, tmp_path / "exports")
    archive = tmp_path / "exports" / f"{src.name}.zip"
    mine = _tree(src)

    answer = client.post("/api/sessions/import", content=archive.read_bytes(),
                         params={"filename": archive.name})
    assert answer.status_code == 409, "the name is taken: say so and stop"
    assert "already in the sessions folder" in answer.json()["detail"]        # LOCAL FIX L89
    assert "not changed" in answer.json()["detail"]
    assert _tree(sessions / src.name) == mine, "the session already there must not change"
    assert [path.name for path in sessions.iterdir()] == [src.name], "no second folder appeared"


def test_import_refuses_a_session_that_carries_no_recording_at_all(monkeypatch, tmp_path) -> None:
    """The half of the predicate that must not move: no stream **and** no lap file is not a drive.

    Accepting the lap files (the item above) must not turn into accepting an empty folder.
    `session.json` with neither shape is the one session the app itself does not list —
    `core.session.is_drive` asks for the stream or a non-empty `laps/` — so importing it would put a
    row in History that opens onto nothing. It is the folder a build that writes no stream leaves
    behind when a session was opened and ended before a lap landed.
    """
    client, sessions = _client(monkeypatch, tmp_path)
    src = _small_session(tmp_path / "elsewhere")      # not in the sessions dir this test imports to
    empty = io.BytesIO()
    with zipfile.ZipFile(empty, "w") as zipped:
        zipped.writestr(f"{src.name}/session.json",
                        (src / "session.json").read_bytes())
    before = _tree(sessions)
    answer = client.post("/api/sessions/import", content=empty.getvalue(),
                         params={"filename": "opened-and-ended.zip"})
    assert answer.status_code == 400, answer.json()
    detail = answer.json()["detail"]
    assert "carry their recording" in detail, detail
    assert "raw.csv.gz" in detail and "laps/" in detail, detail
    assert _tree(sessions) == before, "a refused import must leave no folder behind"


# ------------------------------------------------------------------------------ the round trip
def test_export_delete_import_round_trip(monkeypatch, tmp_path) -> None:
    """G17's whole promise: export a session, delete it, import the zip, get the same session back."""
    import shutil

    client, sessions = _client(monkeypatch, tmp_path)
    src = _small_session(tmp_path)
    before_tree, before_laps, before_id = _tree(src), _lap_facts(src), src.name
    export_session(src, tmp_path / "exports")
    archive = tmp_path / "exports" / f"{src.name}.zip"

    client.post(f"/api/sessions/{src.name}/delete")          # exercised through the app's own route
    shutil.rmtree(src, ignore_errors=True)
    assert list(sessions.iterdir()) == [], "the delete left the folder behind"
    assert "Nothing here yet" in client.get("/history").text

    answer = client.post("/api/sessions/import", content=archive.read_bytes(),
                         params={"filename": archive.name})
    assert answer.status_code == 200, answer.json()
    body = answer.json()
    assert body["session"] == before_id
    assert body["laps"] == 2 and body["files"] >= 3
    assert "imported" in body["sentence"] and "History" in body["sentence"]

    back = sessions / before_id
    assert _tree(back) == before_tree, "the imported session must be the same files, byte for byte"
    assert _lap_facts(back) == before_laps, "the same laps, types and validity as before"
    assert [path.name for path in list_session_folders(sessions)] == [before_id]

    history = client.get("/history").text
    assert "Import Ring" in history and f"/session/{before_id}" in history
    for tab in TABS:
        page = client.get(f"/session/{before_id}?tab={tab}")
        assert page.status_code == 200, f"the imported session does not open on {tab}"
        assert "Import Ring" in page.text
    analysis = client.get(f"/api/sessions/{before_id}/analysis")
    assert analysis.status_code == 200
    assert [lap["number"] for lap in analysis.json()["laps"]] == [1, 2]


@needs(IMOLA_SIMHUB, "the real Imola SimHub drive")
def test_a_real_drive_survives_export_and_import(monkeypatch, tmp_path) -> None:
    """The rig's own Imola SimHub session: the same laps after a round trip.

    This is G17's real evidence: an imported session is not a second-class citizen — the
    type and validity of every lap come from the same reader, and the driving's invalid laps are
    still invalid after the zip comes back.

    G19: those laps are the **drive's** own (`session.json`): 1, 2, 6 and 7 on the development
    copy, 6 and 7 on the rig's, where the driver deleted laps 1 and 2. Deleting laps is a feature;
    what has to survive the round trip is whatever this copy of the drive states.
    """
    client, sessions = _client(monkeypatch, tmp_path)
    export_session(IMOLA_SIMHUB, tmp_path / "exports")
    archive = tmp_path / "exports" / f"{IMOLA_SIMHUB.name}.zip"
    before = _lap_facts(IMOLA_SIMHUB)
    expected_invalid = _recorded_invalid(IMOLA_SIMHUB)
    assert sorted(number for number, _type, valid in before if not valid) == expected_invalid, (
        "History and the recording disagree about the invalid laps before the round trip")
    assert expected_invalid, "the drive has no invalid lap — the round trip would prove nothing"

    answer = client.post("/api/sessions/import", content=archive.read_bytes(),
                         params={"filename": archive.name})
    assert answer.status_code == 200, answer.json()
    back = sessions / IMOLA_SIMHUB.name
    assert _lap_facts(back) == before, "an imported drive must answer for its laps exactly as before"
    invalid = sorted(number for number, _type, valid in _lap_facts(back) if not valid)
    assert invalid == expected_invalid, f"the drive's invalid laps moved: {invalid}"
    assert client.get(f"/session/{IMOLA_SIMHUB.name}?tab=report").status_code == 200
    # the recording is what has to survive the round trip, not the shape this drive happens to have:
    # a stream drive keeps its stream, and a **converted** drive — which has no `raw.csv.gz` at all,
    # because the lap record is the recording (G55) — keeps its lap files. Pinning `raw.csv.gz` here
    # is what let the importer go on refusing every converted drive's Export (rig 2026-12-06).
    assert is_drive(back), "an imported session must be a drive, or History and the four tabs lose it"
    assert rd.has_stream(back) == rd.has_stream(IMOLA_SIMHUB), (
        f"the drive is {rd.shape(IMOLA_SIMHUB)} and the imported copy is {rd.shape(back)}")
    assert len(lap_files(back)) == len(lap_files(IMOLA_SIMHUB)), (
        f"the drive has {len(lap_files(IMOLA_SIMHUB))} laps and the imported copy "
        f"{len(lap_files(back))} — {rd.shape(back)}")


def _four_tabs(root: Path, folder: Path) -> dict[str, list[str]]:
    """The four tabs of one drive as the **driver reads them**, with its own pool of one.

    `ingest.convert.render_pages` renders three of the four (Report, Session, Lines with the ideal)
    because those are what it compares before and after a conversion; this asks all four, on the one
    page function the browser itself goes through (`core.serve.session_page`, the two chunks joined),
    and turns each into the sentences `visible_chunks` keeps — tags, attributes and script payloads
    are not something a person reads. The pool is the drive alone, on both sides of the round trip,
    so the all-time best and the ideal's sectors cannot differ for a reason that is not the import.
    """
    pages: dict[str, list[str]] = {}
    with convert._pages_at(root, [folder]):
        for tab in TABS:
            convert._forget_answers(folder.name)      # a page is measured, never remembered
            page = serve.session_page(folder.name, tab=tab,
                                      withideal=1 if tab == "lines" else 0)
            pages[tab] = convert.visible_chunks(page)
    return pages


@needs(CONVERTIBLE, "the 2026-11-29 11:34 Nordschleife drive")
def test_a_converted_drives_export_can_be_imported_back(monkeypatch, tmp_path) -> None:
    """A converted drive's Export, imported back, is the same drive on all four tabs.

    The defect (rig 2026-12-06): Export a converted drive and the Import button refuses it —
    `ingest.importer.check_session_folder` asked for `raw.csv.gz`, and `ingest.convert` removes an
    intact stream once the lap record holds its rows (G55: the record **is** the recording, the
    driver's decision of 2026-12-03). The app lists such a drive everywhere else (`is_drive` takes
    either shape since the rig's L21), so the one place that said "not a session" was the importer.

    Proved on a **converted copy of a real drive** and not on a fixture: the real 11:34 Nordschleife
    drive is copied into a temporary `sessions/`, converted by the app's own command (which proves
    its three pages identical to the text drive's), exported through `export_session`, deleted, and
    imported back through the page's own endpoint. The recording has to survive, and what the driver
    reads on Report, Graphs, Lines (with the ideal) and Session has to be the same sentences — the
    same promise the synthetic round trip makes, on the shape the driver's own drives are now in.
    """
    import shutil

    client, sessions = _client(monkeypatch, tmp_path)
    folder = sessions / CONVERTIBLE.name
    shutil.copytree(CONVERTIBLE, folder, copy_function=shutil.copy2)

    report = convert.convert_drive(folder, backup_root=tmp_path / "backups")
    assert report["ok"], report
    if report["outcome"] == "already":
        #: The rig's own 11:34 was **converted on 2026-12-05**, so on the rig this copy is already the
        #: shape the round trip is about and `convert_drive` has nothing left to do: it answers
        #: `already` (rig, 2026-12-07, item 2 — the suite failed here for that reason). Accepted, and
        #: not "convert a copy": a converted drive cannot be converted again, and inventing a stream
        #: for it would be inventing a drive. Nothing this test is *for* is lost — the conversion's own
        #: page proof belongs to `tests/test_convert_pages.py` (which needs a stream to make it), and
        #: the subject below is that a drive with **no** `raw.csv.gz` survives Export and Import.
        #: What is kept is the shape check, on either branch, because `already` for a drive that is not
        #: in the converted shape would mean the round trip below is testing something else.
        assert not rd.has_stream(folder), (
            f"`already` for a drive that still has a stream: {rd.shape(folder)}")
    else:
        assert report["outcome"] == "converted", report
        assert report["pages"].get("page") is None, report["pages"]   # the conversion's own page proof
        assert not rd.has_stream(folder), (
            f"the conversion kept the stream — this test is the no-stream shape ({rd.shape(folder)})")
    records = lap_files(folder)
    assert records and all(path.suffix == ".colz" for path in records), rd.shape(folder)
    #: which branch this run took, in one line: the rig's log and the development checkout's log are then
    #: comparable without reading the drive, and `already` here is not a surprise on the rig.
    print(f"the drive: {rd.shape(folder)}, the conversion answered {report['outcome']!r}")

    #: …and the answer the rig's copy gives is checked here rather than only on the rig: this folder
    #: is the converted shape now, so asking the conversion again must say `already` and change
    #: nothing. It is the same predicate the branch above takes, measured on a real drive.
    settled = sorted(path.relative_to(folder).as_posix() for path in folder.rglob("*")
                     if path.is_file())
    again = convert.convert_drive(folder, backup_root=tmp_path / "backups")
    assert again["ok"] and again["outcome"] == "already", again
    assert sorted(path.relative_to(folder).as_posix() for path in folder.rglob("*")
                  if path.is_file()) == settled, (
        f"answering `already` changed the drive: {again['notes']}")

    before = _four_tabs(sessions, folder)
    assert all(before.values()), f"a tab of the converted drive is empty: {before}"

    exported = export_session(folder, tmp_path / "exports")
    archive = Path(exported["path"])
    with zipfile.ZipFile(archive) as zipped:
        names = [name.split("/", 1)[1] for name in zipped.namelist() if "/" in name]
    assert "raw.csv.gz" not in names, "a converted drive has no stream: this is the shape that failed"
    assert f"laps/lap_001.colz" in names, "the record is the recording and it must be in the zip"
    assert f"laps/lap_001.csv" in names, "Export renders every record to the text format too (G55)"

    # the name has to be free for the import, exactly as if the driver had deleted the drive
    shutil.move(str(folder), str(tmp_path / "converted"))
    answer = client.post("/api/sessions/import", content=archive.read_bytes(),
                         params={"filename": archive.name})
    assert answer.status_code == 200, answer.json()
    assert answer.json()["session"] == CONVERTIBLE.name

    back = sessions / CONVERTIBLE.name
    assert is_drive(back), "the imported converted drive must be a drive to History and every page"
    assert [path.suffix for path in lap_files(back)] == [".colz"] * len(records), rd.shape(back)
    # a folder Import itself wrote is a finished session, never a half record: the export drops the two
    # markers (`ingest.export.members`), so nothing here may look like a recording that was interrupted
    assert not (back / "session.inprogress").exists() and not (back / "session.lock").exists()
    assert _four_tabs(sessions, back) == before, (
        "the four tabs of the imported converted drive do not read as they did before the export")
    # and the app itself lists it and opens every tab of it, which is the promise the refusal broke
    assert CONVERTIBLE.name in client.get("/history").text
    for tab in TABS:
        assert client.get(f"/session/{CONVERTIBLE.name}?tab={tab}").status_code == 200, tab


def test_the_import_reads_a_record_the_way_it_reads_a_laps_first_line(tmp_path) -> None:
    """A lap **record** has no first line, so an import has to read its header.

    `_check_header` reads a CSV's first line, and that is the whole per-lap check the importer had.
    Since G55 the lap file is a record (`SCC2`: magic, a u32 header length, a JSON column table, then
    blocks), and opened as text it fails — the assertion below is the old check's answer on the very
    same file, which is why accepting a converted drive's Export needed both halves of this fix.
    """
    from ingest import importer
    from laps import columns as lap_columns

    src = _small_session(tmp_path / "elsewhere")
    text = src / "laps" / "lap_001.csv"
    converted = convert.convert_lap(text)                  # the app's own writer, proved against the text
    assert converted["ok"], converted
    record = lap_columns.lap_record_path(text)
    assert lap_columns.is_record(record)
    importer._check_record_header(record)                  # a real record's header passes

    with pytest.raises(ValueError):
        importer._check_header(record, raw=False)          # the text reader's answer on a record

    # a record from a **newer** build is refused with that sentence, like a newer session.json: the
    # readers themselves refuse it (`laps.columns._walk`), so an import must not install it
    data = record.read_bytes()
    length = int.from_bytes(data[len(lap_columns.RECORD_MAGIC):len(lap_columns.RECORD_MAGIC) + 4],
                            "little")
    start = len(lap_columns.RECORD_MAGIC) + 4
    header = json.loads(data[start:start + length].decode("utf-8"))
    header["version"] = lap_columns.RECORD_VERSION + 1
    blob = json.dumps(header, sort_keys=True).encode("utf-8")
    newer = record.with_name("lap_002.colz")
    newer.write_bytes(lap_columns.RECORD_MAGIC + len(blob).to_bytes(4, "little") + blob
                      + data[start + length:])
    with pytest.raises(ValueError) as refused:
        importer._check_record_header(newer)
    assert "version" in str(refused.value), refused.value


def test_import_accepts_a_zip_that_carries_only_the_lap_records(monkeypatch, tmp_path) -> None:
    """The record **is** the recording (G55): no stream and no text lap file still imports.

    `export_session` writes the rendered text beside every record, so this zip is the hand-packed (or
    other build's) shape — and the one the importer's old predicate refused twice: once for the
    missing `raw.csv.gz`, and once because a record has no first line to check. It is a legal session
    for every reader (`laps.columns.lap_files` prefers the record), so Import must take it, and the
    analysis must answer with the same laps.
    """
    from laps import columns as lap_columns

    client, sessions = _client(monkeypatch, tmp_path)
    src = _small_session(tmp_path / "elsewhere")
    for text in sorted((src / "laps").glob("lap_*.csv")):
        converted = convert.convert_lap(text)
        assert converted["ok"], converted
        text.unlink()                                      # the record is all this zip will carry
    records = sorted((src / "laps").glob("lap_*.colz"))
    assert records and all(lap_columns.is_record(path) for path in records)

    archive = tmp_path / "records-only.zip"
    with zipfile.ZipFile(archive, "w") as zipped:
        zipped.writestr(f"{src.name}/session.json", (src / "session.json").read_bytes())
        for record in records:
            zipped.writestr(f"{src.name}/laps/{record.name}", record.read_bytes())
    answer = client.post("/api/sessions/import", content=archive.read_bytes(),
                         params={"filename": archive.name})
    assert answer.status_code == 200, answer.json()
    back = sessions / src.name
    assert is_drive(back) and [path.suffix for path in lap_files(back)] == [".colz"] * len(records)
    analysis = client.get(f"/api/sessions/{src.name}/analysis")
    assert analysis.status_code == 200, analysis.text
    assert [lap["number"] for lap in analysis.json()["laps"]] == [1, 2]
