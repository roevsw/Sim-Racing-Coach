"""Backup everything and restore on a new PC with no drive rebuilt.

What is pinned here:

* **exact times** — an archive carries its own manifest with every file's size, `st_mtime_ns` and
  SHA-256, and restore writes those times with `os.utime(ns=...)` and checks them again; every
  restored file's size and nanosecond modification time equals the source's, folders included;
* **no rebuilding** — a drive's stored facts (`facts.scb`) and its drive record (`_drive.json`) are
  keyed by `laps.facts.drive_key` (size + `st_mtime_ns`). After a restore into a fresh state root
  the drive record is still fresh (`laps.facts.drive_freshness`), its report is the stored one, and
  reading each lap's facts returns the stored record without rewriting the container;
* **why not an ordinary zip** — the same drive unpacked with `zipfile.extractall` (which resets
  file times) is refused by `drive_key` as "its own files have changed since it was built";
* **the check** — `verify_backup` catches a missing member, a changed member and a member the
  manifest never listed, and refuses a path outside the Sim Coach folder; `restore_backup` refuses
  a damaged archive and writes nothing;
* **refusals are said** — a drive still being recorded refuses the backup; a folder that already
  holds drives or files refuses the restore; settings files this PC already wrote are kept and
  named; nothing is written by a refused request;
* **the app's side** — `/backup`, `POST /api/backup`, `POST /api/backup/verify`,
  `POST /api/backup/restore` (refused from another website), and the command line
  `python -m core.backup backup | verify | restore`.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from analysis import report as report_mod
from analysis import theory
from core import backup, serve, serve_tabs, verdicts
from core.contract import session_folder_name
from core.session import summary
from ingest.synthetic import SyntheticTrack, write_session
from laps import facts, pb
from laps import read as laps_read

HERE = Path(__file__).resolve().parent
import sys

sys.path.insert(0, str(HERE))
from page_paths import assert_no_paths, visible_text  # noqa: E402

#: Whole steps of 100 ns, which is as fine as a Windows disk keeps a file's time.
BASE_TIME = 1_700_000_000_123_456_700


@pytest.fixture
def stores(tmp_path):
    """Point every stored answer at `tmp_path/src/.cache/...` and put the modules back after."""
    src = tmp_path / "src"
    src.mkdir()
    previous = (serve.SESSIONS_DIR, serve.EXPORTS_DIR)
    theory.set_store_directory(src / ".cache" / "theory")      # also points laps.facts beside it
    verdicts.set_directory(src / ".cache" / "verdicts")
    facts.set_directory(src / ".cache" / "facts")
    try:
        yield src
    finally:
        theory.set_store_directory(None)
        verdicts.set_directory(None)
        facts.set_directory(None)
        serve.SESSIONS_DIR, serve.EXPORTS_DIR = previous
        pb.forget()
        laps_read.clear_cache()
        serve_tabs.forget("")
        serve._REPORT_CACHE.clear()
        facts.forget(memory_only=True)
        theory.forget(memory_only=True)
        verdicts.forget()


def _drive(base: Path, *, track_name: str = "Backup Ring", laps: int = 2,
           date: str = "2026-09-01T10:00:00Z", source: str = "native_ams2") -> Path:
    track = SyntheticTrack(track_name, "GP", 1400.0, 7, corners=8, corner_radius_m=25.0)
    folder = write_session(base, track, laps=laps, hz=20.0)
    meta_path = folder / "session.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    meta["date_utc"] = date
    meta["source"] = source
    meta_path.write_text(json.dumps(meta), encoding="utf-8")
    name = session_folder_name(date, str(meta.get("game") or "AMS2"),
                               str(meta.get("track") or ""), str(meta.get("car") or ""))
    target = folder.parent / name
    index = 2
    while target.exists():
        target = folder.parent / f"{name}-{index}"
        index += 1
    folder.rename(target)
    return target


def _odd_times(folder: Path) -> None:
    """Give every file a nanosecond time that a two-second zip header cannot hold."""
    for index, path in enumerate(sorted(folder.rglob("*"))):
        if path.is_file():
            stamp = BASE_TIME + index * 13700
            os.utime(path, ns=(stamp, stamp))


def _prepare(folder: Path) -> dict:
    """Build the stored answers the app's sweep would have built for this drive."""
    answer = summary(folder)
    assert answer.get("lap_details"), "the synthetic drive has laps"
    report = report_mod.build_report(folder)
    assert facts.write_drive(folder, report) is True
    for number, lap in facts.laps_of(folder).items():
        built = facts.of_lap(lap, declared_m=1400.0)
        assert built is not None, number
    return report


def _point(monkeypatch, root: Path) -> None:
    """Make every store and the app's state root follow `root` (a fresh PC's Sim Coach folder)."""
    monkeypatch.setenv("SIMCOACH_STATE_ROOT", str(root))
    theory.set_store_directory(None)
    verdicts.set_directory(None)
    facts.set_directory(None)
    pb.forget()
    laps_read.clear_cache()
    serve_tabs.forget("")
    serve._REPORT_CACHE.clear()
    facts.forget(memory_only=True)
    theory.forget(memory_only=True)
    verdicts.forget()


def _tamper(source: Path, target: Path, *, change: str | None = None,
            drop: str | None = None) -> Path:
    """Rewrite an archive with one member changed, one left out, or one added."""
    with zipfile.ZipFile(source, "r") as original, zipfile.ZipFile(target, "w") as written:
        for info in original.infolist():
            if drop is not None and info.filename == drop:
                continue
            body = original.read(info.filename)
            if change is not None and info.filename == change:
                body = body.replace(b'AMS2', b'AMS3', 1)
                if body == original.read(info.filename):
                    body = body + b" "
            written.writestr(info, body)
        if change == "__extra__":
            written.writestr("sessions/extra/session.json", b"{}")
    return target


# --------------------------------------------------------------------------------------------
# 1. exact times, and no drive rebuilt
# --------------------------------------------------------------------------------------------


def test_backup_restore_keeps_exact_times_and_rebuilds_no_drive(stores, tmp_path: Path) -> None:
    src = stores
    sessions = src / "sessions"
    sessions.mkdir()
    folder = _drive(sessions, laps=2)
    _odd_times(folder)
    report = _prepare(folder)
    before = facts.drive_freshness(folder)
    assert before["fresh"] is True and before["report"]["best_lap"] == report["best_lap"]
    source_facts = {number: facts.read(lap, lap=number)
                    for number, lap in facts.laps_of(folder).items()}

    # extras: a settings file, an export, a claim file that must not travel, and excluded caches
    (src / "overlay-settings.json").write_text(json.dumps({"reference": "best"}), encoding="utf-8")
    os.utime(src / "overlay-settings.json", ns=(BASE_TIME + 1100, BASE_TIME + 1100))
    (src / "exports").mkdir()
    (src / "exports" / "one.zip").write_bytes(b"PK\x05\x06" + b"\0" * 18)
    os.utime(src / "exports" / "one.zip", ns=(BASE_TIME + 1300, BASE_TIME + 1300))
    (folder / "session.lock").write_text('{"pid": 0}', encoding="utf-8")
    (src / ".cache" / "warm").mkdir(parents=True, exist_ok=True)
    (src / ".cache" / "warm" / "claim.json").write_text("{}", encoding="utf-8")
    (src / ".cache" / "second_screen").mkdir(parents=True, exist_ok=True)
    (src / ".cache" / "second_screen" / "token").write_text("secret", encoding="utf-8")

    result = backup.backup_everything(sessions, src, exports_dir=src / "exports",
                                      out_dir=src / "backups", app_version="test")

    assert result["ok"] is True and result["drives"] == 1
    assert result["name"].endswith(backup.SUFFIX) and Path(result["path"]).is_file()
    with zipfile.ZipFile(result["path"], "r") as zipped:
        manifest = json.loads(zipped.read(backup.MANIFEST))
    entries = {entry["path"]: entry for entry in manifest["dirs"] + manifest["files"]}
    session_key = f"sessions/{folder.name}/session.json"
    assert entries[session_key]["mtime_ns"] == (folder / "session.json").stat().st_mtime_ns
    assert entries[session_key]["size"] == (folder / "session.json").stat().st_size
    assert entries[f"sessions/{folder.name}/laps"]["mtime_ns"] == \
        (folder / "laps").stat().st_mtime_ns
    assert entries["overlay-settings.json"]["mtime_ns"] == BASE_TIME + 1100
    assert entries["exports/one.zip"]["mtime_ns"] == BASE_TIME + 1300
    assert not any(path.startswith(".cache/warm") for path in entries)
    assert not any(path.startswith(".cache/second_screen") for path in entries)
    assert not any(path.endswith("session.lock") for path in entries)
    assert any(path.startswith(".cache/facts/") for path in entries)
    excluded = {row["path"]: row["why"] for row in manifest["excluded"]}
    assert ".cache/warm" in excluded and ".cache/second_screen" in excluded

    # restore on a new PC: a fresh sessions folder and a fresh state root
    new = tmp_path / "newpc"
    restored = backup.restore_backup(result["path"], new / "sessions", new,
                                     exports_dir=new / "exports")

    assert restored["ok"] is True
    assert restored["restored"]["drives"] == 1
    assert restored["records"]["fresh"] == 1
    assert restored["records"]["to_rebuild"] == []
    assert "nothing needs rebuilding" in restored["sentence"]
    restored_folder = new / "sessions" / folder.name
    source_files = {path.relative_to(folder).as_posix(): path for path in folder.rglob("*")
                    if path.is_file() and path.name != "session.lock"}
    restored_files = {path.relative_to(restored_folder).as_posix(): path
                      for path in restored_folder.rglob("*") if path.is_file()}
    assert set(restored_files) == set(source_files)
    for name, path in source_files.items():
        assert restored_files[name].stat().st_size == path.stat().st_size, name
        assert restored_files[name].stat().st_mtime_ns == path.stat().st_mtime_ns, name
    assert (restored_folder / "laps").stat().st_mtime_ns == (folder / "laps").stat().st_mtime_ns
    assert (new / "overlay-settings.json").stat().st_mtime_ns == BASE_TIME + 1100
    assert (new / "exports" / "one.zip").stat().st_mtime_ns == BASE_TIME + 1300
    assert not (new / ".cache" / "warm").exists()
    assert not (new / ".cache" / "second_screen").exists()

    # the restored stored answers are this build's answers: no drive is rebuilt
    theory.set_store_directory(new / ".cache" / "theory")
    verdicts.set_directory(new / ".cache" / "verdicts")
    facts.set_directory(new / ".cache" / "facts")
    after = facts.drive_freshness(restored_folder)
    assert after["fresh"] is True and after["why"] == ""
    assert after["report"]["best_lap"] == report["best_lap"]
    assert after["report"]["laps"] == report["laps"]
    record = json.loads((new / ".cache" / "facts" / facts.drive_identity(restored_folder)
                         / facts.DRIVE_FILE).read_text(encoding="utf-8"))
    assert record["key"] == facts._normal_key(facts.drive_key(restored_folder))

    container = facts.container_path(
        next(iter(facts.laps_of(restored_folder).values())), restored_folder)
    stat_before = (container.stat().st_size, container.stat().st_mtime_ns)
    for number, lap in facts.laps_of(restored_folder).items():
        got = facts.read(lap, lap=number)
        assert got is not None, number
        want = source_facts[number]
        assert (got.start_m, got.end_m, got.declared_m, got.marks, got.excursions) == \
            (want.start_m, want.end_m, want.declared_m, want.marks, want.excursions)
    assert (container.stat().st_size, container.stat().st_mtime_ns) == stat_before, \
        "reading the restored facts must not rewrite the stored record"

    # a second restore into the same folder is refused and changes nothing
    snapshot = {path: path.stat().st_mtime_ns for path in new.rglob("*")}
    with pytest.raises(backup.BackupRefused) as refused:
        backup.restore_backup(result["path"], new / "sessions", new, exports_dir=new / "exports")
    assert "nothing was restored" in str(refused.value)
    assert {path: path.stat().st_mtime_ns for path in new.rglob("*")} == snapshot


def test_an_ordinary_zip_restore_would_break_drive_key(stores, tmp_path: Path) -> None:
    """Why the archive carries its own manifest: unzipping loses the nanosecond times."""
    src = stores
    sessions = src / "sessions"
    sessions.mkdir()
    folder = _drive(sessions, laps=1)
    _odd_times(folder)
    _prepare(folder)
    assert facts.drive_freshness(folder)["fresh"] is True

    ordinary = tmp_path / "ordinary.zip"
    with zipfile.ZipFile(ordinary, "w") as zipped:
        for path in sorted(folder.rglob("*")):
            if path.is_file():
                zipped.write(path, f"{folder.name}/{path.relative_to(folder).as_posix()}")
    out = tmp_path / "unzipped"
    with zipfile.ZipFile(ordinary, "r") as zipped:
        zipped.extractall(out)

    extracted = out / folder.name
    state = facts.drive_freshness(extracted)
    assert state["fresh"] is False
    assert state["why"] == "its own files have changed since it was built"


# --------------------------------------------------------------------------------------------
# 2. the check
# --------------------------------------------------------------------------------------------


def test_verify_catches_a_missing_changed_or_extra_member(stores, tmp_path: Path) -> None:
    src = stores
    sessions = src / "sessions"
    sessions.mkdir()
    folder = _drive(sessions, laps=1)
    _prepare(folder)
    result = backup.backup_everything(sessions, src, exports_dir=src / "exports",
                                      out_dir=src / "backups")
    good = backup.verify_backup(result["path"])
    assert good["ok"] is True and good["problems"] == [] and good["drives"] == 1

    missing = _tamper(Path(result["path"]), tmp_path / "missing.scbackup",
                      drop=f"sessions/{folder.name}/session.json")
    report = backup.verify_backup(missing)
    assert report["ok"] is False
    assert any("in the manifest but not in the archive" in problem for problem in report["problems"])

    changed = _tamper(Path(result["path"]), tmp_path / "changed.scbackup",
                      change=f"sessions/{folder.name}/session.json")
    report = backup.verify_backup(changed)
    assert report["ok"] is False
    assert any("does not match its SHA-256" in problem or "bytes" in problem
               for problem in report["problems"])

    extra = _tamper(Path(result["path"]), tmp_path / "extra.scbackup", change="__extra__")
    report = backup.verify_backup(extra)
    assert report["ok"] is False
    assert any("not in its manifest" in problem for problem in report["problems"])

    # a damaged archive is refused by restore before anything is written
    target = tmp_path / "target"
    with pytest.raises(backup.BackupError):
        backup.restore_backup(changed, target / "sessions", target)
    assert not (target / "sessions").exists() or list((target / "sessions").iterdir()) == []

    # a zip that is not a Sim Coach backup at all
    plain = tmp_path / "plain.zip"
    with zipfile.ZipFile(plain, "w") as zipped:
        zipped.writestr("something.txt", b"hello")
    with pytest.raises(backup.BackupError) as caught:
        backup.verify_backup(plain)
    assert "manifest" in str(caught.value)


def test_verify_refuses_a_manifest_path_outside_the_app_folder(tmp_path: Path) -> None:
    bad = tmp_path / "evil.scbackup"
    body = b"bad"
    manifest = {
        "format": backup.FORMAT, "created_utc": "2026-01-01T00:00:00Z", "app_version": None,
        "excluded": [], "counts": {"files": 1, "dirs": 0, "bytes": len(body), "drives": 0},
        "dirs": [],
        "files": [{"path": "../escape.txt", "kind": "file", "size": len(body),
                   "mtime_ns": 1, "sha256": hashlib.sha256(body).hexdigest()}],
    }
    with zipfile.ZipFile(bad, "w") as zipped:
        zipped.writestr(backup.MANIFEST, json.dumps(manifest))
        zipped.writestr("../escape.txt", body)
    report = backup.verify_backup(bad)
    assert report["ok"] is False
    assert any("not a path Sim Coach keeps" in problem for problem in report["problems"])
    target = tmp_path / "target"
    with pytest.raises(backup.BackupError):
        backup.restore_backup(bad, target / "sessions", target)
    assert not (tmp_path / "escape.txt").exists()
    assert not (target / "escape.txt").exists()


# --------------------------------------------------------------------------------------------
# 3. refusals and kept settings
# --------------------------------------------------------------------------------------------


def test_restore_refuses_existing_drives_and_keeps_existing_settings(stores, tmp_path: Path) -> None:
    src = stores
    sessions = src / "sessions"
    sessions.mkdir()
    folder = _drive(sessions, laps=1)
    _prepare(folder)
    (src / "thinning.json").write_text(json.dumps({"runs": [0]}), encoding="utf-8")
    result = backup.backup_everything(sessions, src, exports_dir=src / "exports",
                                      out_dir=src / "backups")

    new = tmp_path / "newpc"
    (new / "sessions").mkdir(parents=True)
    (new / "thinning.json").write_text(json.dumps({"runs": [1]}), encoding="utf-8")
    restored = backup.restore_backup(result["path"], new / "sessions", new,
                                     exports_dir=new / "exports")
    assert restored["ok"] is True
    assert restored["kept"] == ["thinning.json"]
    assert "Kept the settings file" in restored["sentence"]
    assert json.loads((new / "thinning.json").read_text(encoding="utf-8")) == {"runs": [1]}

    # a folder that already holds a drive is never merged into
    other = tmp_path / "otherpc"
    (other / "sessions").mkdir(parents=True)
    _drive(other / "sessions", track_name="Other Ring", laps=1, date="2026-10-01T10:00:00Z")
    with pytest.raises(backup.BackupRefused) as refused:
        backup.restore_backup(result["path"], other / "sessions", other,
                              exports_dir=other / "exports")
    assert "already holds 1 drive" in str(refused.value)
    assert "nothing was restored" in str(refused.value)
    assert list((other / "sessions").iterdir()) and len(list((other / "sessions").iterdir())) == 1


def test_two_backups_in_one_second_get_two_names(stores, tmp_path: Path) -> None:
    from datetime import datetime, timezone

    src = stores
    sessions = src / "sessions"
    sessions.mkdir()
    folder = _drive(sessions, laps=1)
    _prepare(folder)
    moment = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)
    first = backup.backup_everything(sessions, src, exports_dir=src / "exports",
                                     out_dir=src / "backups", now=moment)
    second = backup.backup_everything(sessions, src, exports_dir=src / "exports",
                                      out_dir=src / "backups", now=moment)
    assert first["name"] != second["name"]
    assert first["name"].endswith("-2" + backup.SUFFIX) is False
    assert second["name"].endswith("-2" + backup.SUFFIX)
    assert Path(first["path"]).is_file() and Path(second["path"]).is_file()


def test_backup_refuses_a_name_that_is_not_a_file_name(stores, tmp_path: Path) -> None:
    src = stores
    sessions = src / "sessions"
    sessions.mkdir()
    with pytest.raises(backup.BackupError) as caught:
        backup.backup_everything(sessions, src, out_dir=src / "backups", name="../escape")
    assert "not a file name" in str(caught.value)
    assert not (src / "escape.scbackup").exists()


# --------------------------------------------------------------------------------------------
# 4. the app's routes and the page
# --------------------------------------------------------------------------------------------


def test_backup_routes_back_up_check_and_restore_on_a_new_pc(monkeypatch, tmp_path: Path) -> None:
    src = tmp_path / "src"
    (src / "sessions").mkdir(parents=True)
    (src / "exports").mkdir()
    _point(monkeypatch, src)
    monkeypatch.setattr(serve, "SESSIONS_DIR", src / "sessions")
    monkeypatch.setattr(serve, "EXPORTS_DIR", src / "exports")
    folder = _drive(src / "sessions", laps=1)
    _odd_times(folder)
    _prepare(folder)
    client = TestClient(serve.app)

    page = client.get("/backup")
    assert page.status_code == 200
    assert "id='dobackup'" in page.text and "Back up everything" in page.text
    assert "Backups in the backups folder" in page.text
    assert "fetch(url" in page.text and "/api/backup/restore" in page.text
    assert_no_paths(visible_text(page.text), "the Backup page")

    made = client.post("/api/backup", headers={"Origin": "http://testserver"})
    assert made.status_code == 200, made.text
    body = made.json()
    assert body["ok"] is True and body["drives"] == 1
    assert made.headers["cache-control"] == "no-store"
    name = body["name"]
    archive = src / "backups" / name
    assert archive.is_file()
    assert name in client.get("/backup").text

    checked = client.post("/api/backup/verify", json={"name": name})
    assert checked.status_code == 200 and checked.json()["ok"] is True

    # a damaged copy in the backups folder: the check answers "not complete", never success
    broken = _tamper(archive, src / "backups" / "broken.scbackup",
                     change=f"sessions/{folder.name}/session.json")
    damaged = client.post("/api/backup/verify", json={"name": broken.name})
    assert damaged.status_code == 200 and damaged.json()["ok"] is False
    assert damaged.json()["problems"]

    # another website cannot ask for a backup or a restore
    assert client.post("/api/backup", headers={"Origin": "https://evil.example"}).status_code == 403
    assert client.post("/api/backup/restore", json={"name": name},
                       headers={"Origin": "https://evil.example"}).status_code == 403
    assert client.get("/api/backup").status_code == 405

    # restoring over this PC's own drives is refused
    refused = client.post("/api/backup/restore", json={"name": name})
    assert refused.status_code == 409 and "nothing was restored" in refused.json()["detail"]

    # on a new PC: the archive is copied there and restored by name
    new = tmp_path / "newpc"
    (new / "sessions").mkdir(parents=True)
    (new / "backups").mkdir()
    shutil.copy2(archive, new / "backups" / name)
    _point(monkeypatch, new)
    monkeypatch.setattr(serve, "SESSIONS_DIR", new / "sessions")
    monkeypatch.setattr(serve, "EXPORTS_DIR", new / "exports")

    listed = client.get("/backup").text
    assert name in listed
    restored = client.post("/api/backup/restore", json={"name": name})
    assert restored.status_code == 200, restored.text
    answer = restored.json()
    assert answer["ok"] is True and answer["records"]["fresh"] == 1
    restored_folder = new / "sessions" / folder.name
    assert (restored_folder / "session.json").stat().st_mtime_ns == \
        (folder / "session.json").stat().st_mtime_ns
    assert facts.drive_freshness(restored_folder)["fresh"] is True
    # the Career page reads the kept snapshot (core.career): with none for this pool yet it says
    # it is being prepared and asks for one; once the snapshot exists the page prints the stats
    assert client.get("/career").status_code == 200
    from core import career
    career.refresh(new / "sessions")
    assert "data-stat='laps'" in client.get("/career").text

    # naming a backup that is not there, or a path that does not exist, says so
    assert client.post("/api/backup/verify", json={"name": "nope.scbackup"}).status_code == 400
    assert client.post("/api/backup/restore", json={"name": "../x.scbackup"}).status_code == 400
    assert client.post("/api/backup/restore", json={}).status_code == 400


# --------------------------------------------------------------------------------------------
# 5. the command line: what a new PC does before the app starts
# --------------------------------------------------------------------------------------------


def test_restore_waits_for_a_live_background_pass(monkeypatch, tmp_path: Path) -> None:
    from core import warm

    src = tmp_path / "src"
    (src / "sessions").mkdir(parents=True)
    (src / "exports").mkdir()
    _point(monkeypatch, src)
    monkeypatch.setattr(serve, "SESSIONS_DIR", src / "sessions")
    monkeypatch.setattr(serve, "EXPORTS_DIR", src / "exports")
    folder = _drive(src / "sessions", laps=1)
    _prepare(folder)
    made = backup.backup_everything(src / "sessions", src, exports_dir=src / "exports",
                                    out_dir=src / "backups")
    new = tmp_path / "newpc"
    (new / "sessions").mkdir(parents=True)
    (new / "backups").mkdir()
    shutil.copy2(made["path"], new / "backups" / made["name"])
    _point(monkeypatch, new)
    monkeypatch.setattr(serve, "SESSIONS_DIR", new / "sessions")
    client = TestClient(serve.app)
    claim = warm.take_claim(new / "sessions")
    assert claim is not None
    try:
        refused = client.post("/api/backup/restore", json={"name": made["name"]})
    finally:
        claim.release()
    assert refused.status_code == 409
    assert "background pass" in refused.json()["detail"]
    assert list((new / "sessions").iterdir()) == []
    accepted = client.post("/api/backup/restore", json={"name": made["name"]})
    assert accepted.status_code == 200 and accepted.json()["ok"] is True


def test_command_line_backup_verify_and_restore(stores, tmp_path: Path, capsys) -> None:
    src = stores
    sessions = src / "sessions"
    sessions.mkdir()
    folder = _drive(sessions, laps=1)
    _odd_times(folder)
    _prepare(folder)

    code = backup.main(["backup", "--sessions", str(sessions), "--state-root", str(src),
                        "--exports", str(src / "exports"), "--out", str(src / "backups"),
                        "--name", "roundtrip.scbackup"])
    assert code == 0
    out = capsys.readouterr().out
    assert "the copy was checked and matches" in out
    archive = src / "backups" / "roundtrip.scbackup"
    assert archive.is_file()

    assert backup.main(["verify", str(archive)]) == 0
    assert "the copy is complete" in capsys.readouterr().out

    new = tmp_path / "newpc"
    code = backup.main(["restore", str(archive), "--sessions", str(new / "sessions"),
                        "--state-root", str(new), "--exports", str(new / "exports")])
    assert code == 0
    out = capsys.readouterr().out
    assert "Restored 1 drive" in out and "every file kept its size and time" in out
    restored = new / "sessions" / folder.name / "session.json"
    assert restored.stat().st_mtime_ns == (folder / "session.json").stat().st_mtime_ns

    # restoring again without --replace is refused with a non-zero exit
    assert backup.main(["restore", str(archive), "--sessions", str(new / "sessions"),
                        "--state-root", str(new), "--exports", str(new / "exports")]) == 1
    assert "refused" in capsys.readouterr().err

    # a damaged copy fails `verify` with a non-zero exit
    broken = _tamper(archive, tmp_path / "broken.scbackup",
                     change=f"sessions/{folder.name}/session.json")
    assert backup.main(["verify", str(broken)]) == 1
    assert "NOT complete" in capsys.readouterr().err
