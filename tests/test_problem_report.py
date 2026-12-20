"""The problem report the driver reads and decides to send.

What is pinned here:

* the report is built from the app's own state: versions (app, contract, lap files,
  stored answers, Python, OS, packages), the size of the sessions pool (drives, folders,
  recorded and counted laps, unreadable folders), the recorder, the start-up sweep, the
  overlay, backup and clean-up, the second screen and the error lines the app keeps;
* the pool count reads no lap file and writes nothing into a drive folder: it works from
  the recorded lap list and the stored answers, and a folder it cannot read is counted,
  never named;
* nothing secret or private reaches the report or the page: a token on disk, a
  certificate, a path, a file name, an exception class, a driver's name and the OS user
  name put into the app's own state are all left out, and the report says how many
  items it replaced;
* the page shows the whole report first and writes nothing; **Save report** posts the
  previewed text to `/api/diagnostics/report`, which writes exactly one file whose
  contents equal the preview, only from the app's own page; a foreign or tampered
  request writes nothing;
* the report is offline plain text: the page carries no external asset and no URL
  outside the SVG namespace, every page links to it from the footer, and the page script
  passes the script audit.
"""

from __future__ import annotations

import html
import json
import platform
import re
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from analysis import theory
from core import contract, diagnostics, driver, second_screen, serve, verdicts, warm
from core import session as session_mod
from ingest.synthetic import SyntheticTrack, write_session
from installer import script_check
from laps import facts, pb
from laps import read as laps_read

from page_paths import assert_no_paths, path_evidence, visible_text
from real_drives import drive, needs, require

REPO = Path(__file__).resolve().parent.parent
HERE = Path(__file__).resolve().parent


# ---------------------------------------------------------------------------------- fixtures
@pytest.fixture
def world(tmp_path, monkeypatch):
    """A sessions folder, a state root and every store under `tmp_path`, put back after."""
    sessions = tmp_path / "sessions"
    sessions.mkdir()
    exports = tmp_path / "exports"
    exports.mkdir()
    state_root = tmp_path / "state"
    state_root.mkdir()
    monkeypatch.setenv("SIMCOACH_STATE_ROOT", str(state_root))
    monkeypatch.setattr(serve, "SESSIONS_DIR", sessions)
    monkeypatch.setattr(serve, "EXPORTS_DIR", exports)
    monkeypatch.setattr(serve, "_service", None)
    monkeypatch.setattr(second_screen, "_current", None)
    # the sweep's last spawn (`core.warm.LAST_SPAWN`) and the overlay feed are process-wide state:
    # another test in this worker may have left a failed spawn or a feed behind, and the report
    # reads them, so start each test from none and let monkeypatch put the old ones back
    monkeypatch.setattr(warm, "LAST_SPAWN", {})
    from core import overlay_feed

    monkeypatch.setattr(overlay_feed, "_FEED", None)
    previous = (serve.SESSIONS_DIR, serve.EXPORTS_DIR)
    theory.set_store_directory(state_root / ".cache" / "theory")
    verdicts.set_directory(state_root / ".cache" / "verdicts")
    facts.set_directory(state_root / ".cache" / "facts")
    warm.set_claim_directory(state_root / ".cache" / "warm")
    try:
        yield SimpleNamespace(root=tmp_path, sessions=sessions, exports=exports, state=state_root)
    finally:
        theory.set_store_directory(None)
        verdicts.set_directory(None)
        facts.set_directory(None)
        warm.set_claim_directory(None)
        serve.SESSIONS_DIR, serve.EXPORTS_DIR = previous
        serve._REPORT_CACHE.clear()
        pb.forget()
        laps_read.clear_cache()
        verdicts.forget()
        facts.forget(memory_only=True)


def _drive(base: Path, name: str = "Test Ring", laps: int = 2) -> Path:
    return write_session(base, SyntheticTrack(name, "GP", 1400.0, 7, corners=8, corner_radius_m=25.0),
                         laps=laps, hz=20.0, stream=False, worker=False)


def _preview(page_text: str) -> str:
    match = re.search(r"<pre class='report' id='report-preview'[^>]*>(.*?)</pre>", page_text, re.S)
    assert match, "the Diagnostics page has no report preview"
    return html.unescape(match.group(1))


def _client() -> TestClient:
    return TestClient(serve.app)


def _report(world, **kwargs) -> str:
    return diagnostics.build_report(app_version=serve.APP_VERSION, sessions_dir=world.sessions,
                                    state_root=world.state, **kwargs)


def _tree(path: Path) -> dict[str, tuple[int, int]]:
    return {item.relative_to(path).as_posix(): (item.stat().st_size, item.stat().st_mtime_ns)
            for item in path.rglob("*") if item.is_file()}


# ------------------------------------------------------------------------- what the report says
def test_the_report_names_the_versions_formats_and_environment(world) -> None:
    text = _report(world)
    assert text.startswith(diagnostics.REPORT_TITLE + "\n")
    assert re.search(r"^Made \d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2} local time on this PC$",
                     text, re.M)
    assert f"Sim Coach {serve.APP_VERSION}" in text
    assert f"Contract {contract.CONTRACT_VERSION}" in text
    assert f"Lap files {contract.FORMAT_VERSION}" in text
    assert (f"Stored answers facts {facts.FACTS_VERSION}, rules {facts.RULES_VERSION}, "
            f"verdict {facts.VERDICT_VERSION}, drive {facts.DRIVE_VERSION}, "
            f"drive rules {facts.DRIVE_RULES}") in text
    assert f"Python {platform.python_version()}, 64-bit" in text
    assert platform.system() in text
    assert "numpy " in text and "pandas " in text


def test_the_report_explains_what_it_holds_and_what_it_leaves_out(world) -> None:
    text = _report(world)
    for phrase in (
        "Sim Coach sends nothing anywhere",
        "WHAT THIS FILE HOLDS, AND WHY",
        "WHAT IS LEFT OUT, ON PURPOSE",
        "Tokens and pairing addresses, certificates and keys, folder and file paths,",
        "and user names",
        "VERSIONS", "POOL", "RECORDER", "START-UP SWEEP", "OVERLAY", "BACKUP AND CLEAN-UP",
        "SECOND SCREEN", "RECENT ERRORS",
        "The console window is not saved to a file",
    ):
        assert phrase in text, phrase


def test_the_report_counts_the_pool_from_the_drive_folders(world) -> None:
    first = _drive(world.sessions, "Ring One", laps=2)
    second = _drive(world.sessions, "Ring Two", laps=3)
    driver.write(second, "Friend Name")
    # Store the answers the way the start-up sweep does (the report itself never builds them).
    folders = session_mod.list_session_folders(world.sessions)
    serve.warm_verdicts(folders, pause_s=0.0)
    counted = sum(len(pb.qualifying(session_mod.summary(folder))) for folder in folders)
    text = _report(world)
    assert "  Drives 2\n" in text
    assert "  Folders 2 drive folder(s)\n" in text
    assert f"  Laps counted {counted:,} (whole, valid, timed laps, from the stored answers)" in text
    assert "  Laps recorded 5 " in text
    assert "  Other drivers 1 drive(s) belong to another driver" in text
    assert "  Could not read 0 folder(s)" in text
    assert "  Stored answers 2 of 2 folder(s) already answered" in text
    # and without stored answers the report is honest: the recorded lap list is counted,
    # the verdict count is "not reported yet" instead of zero
    verdicts.forget()
    for path in (world.state / ".cache" / "verdicts").glob("*.json"):
        path.unlink()
    cold = _report(world)
    assert "  Laps recorded 5 " in cold
    assert "Laps counted not reported yet: stored answers cover 0 of 2 folder(s)" in cold


def test_an_empty_folder_and_an_unreadable_folder_are_counted_and_not_named(world) -> None:
    _drive(world.sessions, "Good Ring", laps=1)
    empty = world.sessions / "empty-session-folder"
    empty.mkdir()
    (empty / "session.json").write_text(json.dumps({"laps": []}), encoding="utf-8")
    broken = world.sessions / "broken-secret-name"
    broken.mkdir()
    (broken / "session.json").write_text("{not json", encoding="utf-8")
    unreadable = world.sessions / "unreadable-record-folder"
    unreadable.mkdir()
    (unreadable / "session.json").mkdir()
    stray = world.sessions / "stray-folder"
    stray.mkdir()
    text = _report(world)
    assert "  Could not read 2 folder(s)" in text
    assert "1 empty folder(s) left out" in text
    assert "1 folder(s) without a session record" in text
    assert "broken-secret-name" not in text
    assert "empty-session-folder" not in text
    assert "stray-folder" not in text
    assert "JSONDecodeError" not in text


def test_the_report_is_built_without_reading_a_lap_file(world, monkeypatch) -> None:
    """A pool of recorded lap lists costs no lap read: `laps.read` and `laps.columns` stay shut."""
    folder = _drive(world.sessions, "Cold Ring", laps=2)
    _tree(folder)
    before = _tree(world.sessions)
    calls: list[str] = []

    def refuse(*args, **kwargs):
        calls.append("read")
        raise AssertionError("the Diagnostics report opened a lap file")

    monkeypatch.setattr("laps.read.classify_folder", refuse)
    text = _report(world)
    assert not calls, calls
    assert "  Drives 1\n" in text
    assert _tree(world.sessions) == before, "the Diagnostics report wrote into the sessions folder"


def test_each_part_of_the_app_state_is_reported(world, monkeypatch) -> None:
    live = {
        "recording": False, "connected": True, "paused": False, "game_running": True,
        "sample_hz": 60.0, "frames_written": 1234, "message": "waiting on the grid",
        "error": None,
        "poll": {"asks_per_s": 60.0, "source_hz": 60.0, "margin": 1.0, "shortfall": False},
    }
    monkeypatch.setattr(serve, "service_state", lambda: dict(live))
    # an overlay choice, a backup file, a clean-up log and a running-looking listener
    (world.state / "overlay-settings.json").write_text(
        json.dumps({"reference": "all_time_pb", "allow_invalid": True}), encoding="utf-8")
    backups = world.state / "backups"
    backups.mkdir(parents=True)
    (backups / "sim-coach-backup-2026-12-19_2040.scbackup").write_bytes(b"x" * 32)
    (world.state / "thinning.json").write_text(json.dumps({"runs": [{
        "at": "2026-12-20T01:02:03", "drives": 2, "laps": 3, "bytes": 100,
        "refused": ["a folder: not cleaned"], "unreadable": [], "undated": 0,
        "left_only_invalid": 0, "rule": "drives take 1 GB, under 5 GB: drives older than 6 months",
    }]}), encoding="utf-8")
    monkeypatch.setattr(second_screen, "_current",
                        SimpleNamespace(scheme="https", port=8787, polls=5, poll_last_s=0.012))
    text = _report(world)
    assert "  State not recording, connected, not paused" in text
    assert "  Game running yes" in text
    assert "  Sample rate 60.0 Hz" in text
    assert "  Frames written 1,234" in text
    assert "  Poll 60.0 asks a second against 60.0 Hz (margin 1.00, shortfall no)" in text
    assert "  Source waiting on the grid" in text
    assert "  Reference all_time_pb — my best lap ever on this car and track" in text
    assert "  Invalid reference allowed yes" in text
    assert "  Feed not started in this window" in text
    assert re.search(r"  Backups 1 in the backups folder; newest \d{4}-\d{2}-\d{2} "
                     r"\d{2}:\d{2}:\d{2} UTC, 32 B", text)
    assert "  Clean-up last run 2026-12-20 01:02:03: 2 drive(s), 3 lap(s) removed; 1 refused" in text
    assert "  Listener running on port 8787 (https); 5 poll(s) answered, last 12 ms" in text
    assert "  Token, pairing addresses, certificate and key are left out" in text
    assert "  Running no" in text


def test_a_missing_sessions_folder_is_an_answer_not_a_crash(world) -> None:
    shutil.rmtree(world.sessions)
    text = _report(world)
    assert "  Drives 0\n" in text
    assert "  Folders 0 drive folder(s)\n" in text
    page = _client().get("/diagnostics")
    assert page.status_code == 200
    assert "Sim Coach problem report" in _preview(page.text)


def test_the_startup_sweep_and_overlay_health_are_reported(world, monkeypatch) -> None:
    from core import overlay_feed

    warm.remember_priority({"mode": "background", "confirmed": True, "priority_class": 32,
                            "error": None, "note": "running at idle priority"}, pool=world.sessions)
    warm.remember_page_counters({"folders": 163, "seconds": 512.3, "page_waits": 4,
                                 "waited_s": 0.2, "page_last": "History"}, pool=world.sessions)
    warm.remember_redo({"of": 3, "done": 2, "started": 100.0}, pool=world.sessions, finished=False)
    warm.remember_page("Lines", 3.2, folder="some-drive-folder")
    monkeypatch.setattr(overlay_feed, "current", lambda: object())
    monkeypatch.setattr(overlay_feed, "answer", lambda **kwargs: {
        "age_s": 0.5, "stale": False,
        "health": {"refreshes": 12, "last_build_ms": 4.25, "error": None,
                   "build_error": "the map could not be read from D:\\Users\\Alice\\map.json"},
    })
    text = _report(world)
    assert "  Priority background (confirmed: yes)" in text
    assert "  Note running at idle priority" in text
    assert "  Updating 2 of 3 drive(s) (running: no, finished: no)" in text
    assert "  Page waits 4 time(s), 0.2 s; slow pages 1 of 1 over 2 s (slowest 3.2 s on Lines)" in text
    assert "  Last sweep 163 folder(s) in 512.3 s" in text
    assert "  Feed running; values 0.5 s old, not stale" in text
    assert "  Refreshes 12; last build 4.2 ms" in text
    assert "the map could not be read from" in text
    assert "Alice" not in text and "map.json" not in text and str(world.sessions) not in text
    assert diagnostics.forbidden_findings(text, diagnostics._known_secrets(world.state)) == []


# ------------------------------------------------------------------------------ privacy rules
def test_the_report_leaves_out_tokens_certificates_paths_names_and_exceptions(world, monkeypatch) -> None:
    secret = "SECRET_TOKEN_0123456789abcd"
    (world.state / ".cache" / "second_screen" / "tls").mkdir(parents=True)
    (world.state / ".cache" / "second_screen" / "token").write_text(secret + "\n", encoding="utf-8")
    (world.state / ".cache" / "second_screen" / "tls" / "cert.pem").write_text(
        "-----BEGIN CERTIFICATE-----\nMIIBsecret\n-----END CERTIFICATE-----\n", encoding="utf-8")
    (world.state / ".cache" / "second_screen" / "tls" / "key.pem").write_text(
        "-----BEGIN PRIVATE KEY-----\nMIIBsecret\n-----END PRIVATE KEY-----\n", encoding="utf-8")
    folder = _drive(world.sessions, "Private Ring", laps=1)
    driver.write(folder, "Alice Driver")

    hostile = {
        "recording": True, "connected": True, "paused": False, "game_running": True,
        "sample_hz": 60.0, "frames_written": 7,
        "message": f"failed to read D:\\Users\\Alice\\Documents\\lap_001.csv with {secret}",
        "error": f"OSError: [Errno 13] Permission denied: 'C:\\Users\\Alice\\{secret}'",
    }
    monkeypatch.setattr(serve, "service_state", lambda: dict(hostile))
    monkeypatch.setenv("USERNAME", "Alice")
    monkeypatch.setenv("USER", "Alice")
    (world.state / "thinning.json").write_text(json.dumps({"runs": [{
        "at": "2026-12-20T01:02:03", "drives": 0, "laps": 0, "bytes": 0,
        "refused": [f"a folder: not cleaned, D:\\Users\\Alice\\lap_001.csv ({secret})"],
        "unreadable": [f"a folder: EmptyLap: /home/alice/sessions/x/lap_001.csv ({secret})"],
    }]}), encoding="utf-8")
    cpu_log = world.root / "cpu.log"
    cpu_log.write_text(
        "12:00:00,error=OSError: D:\\Users\\Alice\\key.pem -----BEGIN PRIVATE KEY-----\n",
        encoding="utf-8")
    monkeypatch.setenv("SIMCOACH_THREAD_CPU_LOG", str(cpu_log))

    text = _report(world)
    for bad in (secret, "Alice", "Users", "Documents", "lap_001", "cert.pem", "key.pem",
                "BEGIN CERTIFICATE", "PRIVATE KEY", "EmptyLap", "OSError", "PermissionError",
                "D:\\", "C:\\", "/home/", "session.json"):
        assert bad not in text, f"{bad!r} reached the report"
    assert path_evidence(text) == {}
    assert diagnostics.forbidden_findings(text, diagnostics._known_secrets(world.state)) == []
    assert "Redacted" in text and diagnostics.LEFT_OUT in text
    assert "Thread CPU log 1 line(s) kept" in text
    # the sentence survives with the secret parts taken out
    assert "failed to read" in text
    # and the page that shows it carries the same clean text
    page = _client().get("/diagnostics")
    shown = _preview(page.text)
    for bad in (secret, "Alice", "D:\\", "BEGIN CERTIFICATE", "PRIVATE KEY", "OSError"):
        assert bad not in shown, bad
    assert_no_paths(visible_text(page.text), "the Diagnostics page")


def test_a_tampered_report_is_refused_and_nothing_is_written(world) -> None:
    good = _report(world)
    with pytest.raises(diagnostics.ReportRefused):
        diagnostics.save_report(good + "\nD:\\Users\\Alice\\secret.txt\n", state_root=world.state)
    assert not (world.state / "problem-reports").exists()
    with pytest.raises(diagnostics.ReportRefused):
        diagnostics.save_report("not a report", state_root=world.state)
    with pytest.raises(diagnostics.ReportRefused):
        diagnostics.save_report("", state_root=world.state)
    assert not (world.state / "problem-reports").exists()


# ----------------------------------------------------------------------------- page and saving
def test_the_page_shows_the_preview_writes_nothing_and_has_no_external_asset(world) -> None:
    _drive(world.sessions, "Page Ring", laps=2)
    before = _tree(world.sessions)
    state_before = _tree(world.state)
    client = _client()
    page = client.get("/diagnostics")
    assert page.status_code == 200
    preview = _preview(page.text)
    assert preview.startswith(diagnostics.REPORT_TITLE + "\n")
    assert "VERSIONS" in preview and "POOL (the sessions folder" in preview
    assert not (world.state / "problem-reports").exists(), "loading the page wrote the report file"
    assert _tree(world.sessions) == before, "loading the page wrote into a drive folder"
    assert _tree(world.state) == state_before, "loading the page wrote into the state root"
    assert script_check.check_page(page.text, "the Diagnostics page") == []
    assert_no_paths(visible_text(page.text), "the Diagnostics page")
    hosts = {host.split(":")[0].lower()
             for host in re.findall(r"https?://([^/\s\"'<>)]+)", page.text)}
    assert hosts <= {"www.w3.org"}, hosts
    assert 'href="/diagnostics"' in serve._page("<p>x</p>", "")
    assert "Problem report" in serve._page("<p>x</p>", "")


def test_save_report_writes_one_file_equal_to_the_preview_only_when_clicked(world) -> None:
    folder = _drive(world.sessions, "Save Ring", laps=2)
    before = _tree(folder)
    client = _client()
    page = client.get("/diagnostics")
    assert page.status_code == 200
    preview = _preview(page.text)
    target = world.state / "problem-reports" / diagnostics.REPORT_NAME
    assert not target.exists()
    assert not target.parent.exists()

    saved = client.post("/api/diagnostics/report", json={"text": preview},
                        headers={"Origin": "http://testserver"})
    assert saved.status_code == 200, saved.text
    body = saved.json()
    assert body["saved"] is True and body["name"] == diagnostics.REPORT_NAME
    assert body["folder"] == diagnostics.REPORTS_DIR
    assert "nothing was sent" in body["sentence"]
    assert saved.headers.get("cache-control") == "no-store"
    assert target.is_file()
    assert target.read_text(encoding="utf-8") == preview
    assert [item.name for item in target.parent.iterdir()] == [diagnostics.REPORT_NAME]
    assert _tree(folder) == before

    # pressing the button again replaces the one file, never makes a second
    again = client.post("/api/diagnostics/report", json={"text": preview},
                        headers={"Origin": "http://testserver"})
    assert again.status_code == 200
    assert [item.name for item in target.parent.iterdir()] == [diagnostics.REPORT_NAME]


def test_only_the_app_page_can_save_and_a_bad_request_writes_nothing(world) -> None:
    client = _client()
    preview = _preview(client.get("/diagnostics").text)
    target = world.state / "problem-reports" / diagnostics.REPORT_NAME
    assert client.post("/api/diagnostics/report", json={"text": preview},
                       headers={"Origin": "https://evil.example"}).status_code == 403
    assert client.post("/api/diagnostics/report", json={"text": preview},
                       headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
    assert client.get("/api/diagnostics/report").status_code == 405
    assert client.post("/api/diagnostics/report", json={}).status_code == 400
    assert client.post("/api/diagnostics/report", json={"text": "hello"}).status_code == 400
    assert not target.exists()
    refused = client.post("/api/diagnostics/report",
                          json={"text": preview + "\n/home/someone/private/lap_001.csv\n"})
    assert refused.status_code == 400
    assert "nothing was written" in refused.json()["detail"]
    assert not target.exists()


def test_the_manual_wording_is_on_the_page_and_in_chapter_17() -> None:
    chapter = (REPO / "docs" / "manual" / "chapters" / "17-troubleshooting-and-faq.md").read_text(
        encoding="utf-8")
    assert "Problem report" in chapter
    assert "problem-reports" in chapter
    body = diagnostics.page_body("Sim Coach problem report\n")
    assert "sends nothing anywhere" in body
    assert "Save report" in body
    assert "problem-reports" in body


# -------------------------------------------------------------------------- the real drive pool
REAL = drive("2026-12-12_0335_ams2_nurburgring-2020_formula-hitech-gen1-model3-2")
REAL_SIMHUB = drive("2026-12-12_0335_ams2_nurburgring-2020_formula-hitech-gen1-model3")


@needs(REAL, "the 12 Dec native Nordschleife drive")
def test_the_report_on_the_real_native_drive(world) -> None:
    folder = require(REAL, "the 12 Dec native Nordschleife drive")
    shutil.copytree(folder, world.sessions / folder.name)
    text = _report(world)
    assert "  Drives 1\n" in text
    assert "  Folders 1 drive folder(s)\n" in text
    assert "  Laps recorded " in text
    assert "  Could not read 0 folder(s)" in text
    assert diagnostics.forbidden_findings(text, diagnostics._known_secrets(world.state)) == []
    assert_no_paths(text, "the report on the real drive")


@needs(REAL, "the 12 Dec native Nordschleife drive")
@needs(REAL_SIMHUB, "the 12 Dec SimHub Nordschleife drive")
def test_two_folders_of_one_drive_are_counted_once(world) -> None:
    native = require(REAL, "the 12 Dec native Nordschleife drive")
    simhub = require(REAL_SIMHUB, "the 12 Dec SimHub Nordschleife drive")
    shutil.copytree(native, world.sessions / native.name)
    shutil.copytree(simhub, world.sessions / simhub.name)
    folders = session_mod.list_session_folders(world.sessions)
    serve.warm_verdicts(folders, pause_s=0.0)
    counted = len(pb.qualifying(session_mod.summary(world.sessions / native.name)))
    text = _report(world)
    assert "  Drives 1\n" in text
    assert "  Folders 2 drive folder(s)\n" in text
    assert "  Folded drives 1 recorded in more than one folder, counted once" in text
    assert f"  Laps counted {counted:,} (whole, valid, timed laps, from the stored answers)" in text
    assert "  Stored answers 2 of 2 folder(s) already answered" in text
