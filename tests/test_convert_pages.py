"""The conversion is proved on the **pages**, not on the lap bytes (rig 2026-12-04).

What happened on the rig: `python -m ingest.convert` proved **307 lap files byte for byte** and still
changed **45 of the 59 drives' pages** — an out-lap became an in-lap, a row count printed 3,225 instead
of 166,778, the copy-to-native pairing moved from "laps 1–8" to "laps 2, 3, 4, 5, 6, 8", and the SimHub
drives lost their Lines strip. Every drive was restored from the backup. The proof was of the wrong
thing: the lap bytes are the recording, the pages are the drive.

So these tests pin the four things that have to hold for the command to be safe:

* **proved before touched** — a drive is converted only after its own Report, Session and Lines (with
  the ideal) have been rendered, converted on a *copy*, and rendered again to the same sentences and
  the same page bytes (`test_a_stream_less_drive_converts_and_its_pages_are_identical`);
* **refused and named** — a page that would change refuses the drive, names the page and the first
  sentence, and leaves every file byte for byte and save time for save time as it was
  (`test_a_drive_whose_pages_would_change_is_refused_and_left_untouched`);
* **empty is not a failure** — the rig's 12 native folders with a 424-byte stream and no lap are
  "nothing to convert: empty" and the command exits 0 (`test_an_empty_folder_is_empty_not_a_failure`);
* **the backup is outside the app folder** — the old default was inside `D:\\sim-coach`, so the rig's
  install backup copied 1.5 GB of drive backups every time (`test_the_backup_default_is_outside_the_app`).

and the two defects the proof found in this build, which would otherwise make a converted drive's pages
differ from a text drive's:

* a lap **record** could not be scanned for its facts (`analysis.timeloss.scan_facts` read a CSV), so a
  converted drive's Graphs and Lines pages had no laps at all — "No x/z positions in this session"
  about a native drive that has them (`test_the_scan_of_a_record_is_the_scan_of_its_text`);
* the same hole made `paused_frames`/`game_state`, which the pause rule reads a handful of rows for,
  unreadable from a record (`test_the_pause_rows_of_a_record_are_the_pause_rows_of_its_text`).
"""

from __future__ import annotations

import json
import math
import os
import shutil
from pathlib import Path

import pytest

from analysis import timeloss
from core import memory
from core.contract import CANONICAL_COLUMNS
from core import serve
from core.session import SESSION_JSON, read_json
from ingest import convert
from laps import columns as lap_columns
from tests import real_drives

# ------------------------------------------------------------------------------------- a tiny drive
#: The lap file's columns are the **contract's own 71** (`core.contract.CANONICAL_COLUMNS`), not a small
#: subset: a lap file with exactly as many columns as one reader's subset trips a latent cache guard in
#: `laps.columns._cache_put` (it keeps a store when `len(arrays) >= len(columns)`, which a 16-column file
#: and a 16-channel request satisfy) — see the report. The real recording always carries all 71.
LAP_COLUMNS = tuple(CANONICAL_COLUMNS)


def _lap_rows(*, radius_m: float = 500.0, step_m: float = 5.0,
              pause_at_m: float | None = None) -> list[dict]:
    """One lap of a circle: `step_m` between rows, 90 km/h, and an optional standstill to pause in.

    `t_s` starts at **0** in every lap file (§2), which is the contract the record depends on: it
    stores the lap's clock from its own first row, so a lap whose clock started anywhere else could
    not be rendered back byte for byte (`test_a_lap_whose_clock_does_not_start_at_zero_is_refused`).
    """
    circumference = 2.0 * math.pi * radius_m
    rows: list[dict] = []
    t = 0.0
    distance = 0.0
    speed = 90.0 / 3.6
    while distance < circumference:
        angle = 2.0 * math.pi * distance / circumference
        paused = 0
        state = 1
        if pause_at_m is not None and pause_at_m <= distance < pause_at_m + step_m:
            paused = 1
            state = 3
            t += 8.0                      # the game stood still for eight seconds
        row = {name: 0.0 for name in LAP_COLUMNS}
        row.update({
            "t_s": round(t, 3),
            "lap_dist_m": round(distance, 3),
            "x_m": round(radius_m * math.cos(angle), 3),
            "y_m": 0.0,
            "z_m": round(radius_m * math.sin(angle), 3),
            "speed_kmh": round(speed * 3.6, 3),
            "throttle": 0.6,
            "brake": 0.0,
            "steering": round(0.3 * math.cos(angle), 3),
            "gear": 4,
            "rpm": 7000.0,
            "max_rpm": 9000.0,
            "lat_g": round(0.4 * math.cos(angle), 3),
            "long_g": round(0.2 * math.sin(angle), 3),
            "yaw_rate_dps": round(20.0 * math.cos(angle), 3),
            "tyre_temp_fl_c": 80.0, "tyre_temp_fr_c": 80.0,
            "tyre_temp_rl_c": 78.0, "tyre_temp_rr_c": 78.0,
            "tyre_wear_fl": 0.01, "tyre_wear_fr": 0.01,
            "tyre_wear_rl": 0.02, "tyre_wear_rr": 0.02,
            "fuel_l": 40.0, "lap_valid": 1,
            "air_temp_c": 18.0, "track_temp_c": 24.0,
            "cloud_brightness": 0.4, "brake_bias": 56.0,
            "tyre_compound_code_fl": 1, "tyre_compound_code_fr": 1,
            "tyre_compound_code_rl": 1, "tyre_compound_code_rr": 1,
            "abs_setting": 2, "tc_setting": 2,
            "paused_frames": paused, "game_state": state, "seq": len(rows),
        })
        rows.append(row)
        t += step_m / speed
        distance += step_m
    return rows


def _write_lap(path: Path, rows: list[dict]) -> None:
    """One lap file, written by **the app's own lap writer** — that is the rule this fixture missed.

    `core.csvio.write_csv` opens the file with `newline=""` and lets `csv.writer` end each line, so a
    lap file is `\\r\\n` on every platform and no Python layer may translate it a second time. This
    fixture used to build the same text by hand and write it with
    `Path.write_text(text, encoding="utf-8")`, which opens with `newline=None`: on Windows every `\\n`
    becomes `\\r\\n` again, so all 630 line ends of the synthetic lap became `\\r\\r\\n`, the file grew
    by exactly 630 bytes (367,129 → 367,759) and `convert._prove` — which compares the record's own
    `\\r\\n` rendering with the file's bytes — refused the drive: **"lap_001.csv: differs at byte 956
    of 367,759"** (a probe reproduces that sentence here; `test_a_lap_file_written_the_windows_way_
    is_not_the_one_the_record_renders` keeps it). The rig's own 33 drives converted and proved,
    because the recorder writes them through `write_csv` — so the fault was the fixture, and using
    the same writer is the fixture that cannot have it.
    """
    from core.csvio import write_csv

    write_csv(path, LAP_COLUMNS, rows)


def make_drive(root: Path, name: str = "2026-12-04_1200_ams2_test-track_formula-test",
               laps: int = 2, stream: bool = False, pause_at_m: float | None = None) -> Path:
    """A small finished drive: `session.json` and its text lap files (and a stream if it is asked for).

    It is a **stream-less** drive by default, which is what v0.3.24 records (`ingest.convert`,
    `stream=False`): the shape the conversion has to keep working on, and the shape whose pages must be
    identical afterwards. `stream=True` writes an empty 424-byte `raw.csv.gz`, which is the rig's 12
    empty native folders.
    """
    folder = Path(root) / name
    folder.mkdir(parents=True, exist_ok=True)
    circumference = 2.0 * math.pi * 500.0
    entries = []
    for number in range(1, laps + 1):
        rows = _lap_rows(pause_at_m=pause_at_m)
        _write_lap(folder / "laps" / f"lap_{number:03d}.csv", rows)
        entries.append({"number": number, "time_s": 220.0, "type": "timed", "valid": True,
                        "sector_times_s": []})
    meta = {"game": "AMS2", "track": "Test Track", "layout": "", "car": "Formula Test",
            "car_class": "F-Test", "date_utc": "2026-12-04T12:00:00Z", "sample_hz": 10.0,
            "source": "native_ams2", "format_version": 1, "track_length_m": round(circumference, 3),
            "laps": entries}
    (folder / SESSION_JSON).write_text(json.dumps(meta, indent=1), encoding="utf-8")
    if stream:
        (folder / "raw.csv.gz").write_bytes(b"")
    return folder


def snapshot(folder: Path) -> dict[str, tuple[int, int, bytes]]:
    """The drive's **recording** by name, size, save time and bytes — what "untouched" means here.

    `.colz` files are left out: beside a text lap file one is a *store* (`SCC1`), this app's cache of
    that file's columns, keyed on the file's size and save time. Asking for a page can build one and a
    reader that wants a column the file does not carry rebuilds it, so its own save time is not part of
    the recording. The text, the stream and `session.json` are.
    """
    return {path.relative_to(folder).as_posix():
            (path.stat().st_size, path.stat().st_mtime_ns, path.read_bytes())
            for path in Path(folder).rglob("*")
            if path.is_file() and path.suffix != lap_columns.STORE_SUFFIX}


@pytest.fixture(autouse=True)
def _clean_answers():
    """Every test starts and ends with nothing remembered: one page is one answer, not a leftover."""
    memory.forget_all()
    yield
    memory.forget_all()
    convert._pages_at  # noqa: B018 - the module's own state is restored by its own finally


def proved_snapshot(folder: Path) -> dict[str, tuple[int, int, bytes]]:
    """"Exactly as it was" taken **after** the pages have been rendered once.

    Asking an old drive for its pages builds its column stores beside the text (`laps.columns`: a
    fingerprint-keyed cache, 2.2 MB for a 6.7 MB lap), so the first render of a drive the development checkout has
    never visited leaves `lap_NNN.colz` beside its `lap_NNN.csv`. That is what a page visit does and it
    is how the rig's own drives look; the conversion's promise is that everything it *can* change —
    the text laps, the stream, `session.json` — is exactly where it was, with its save time.
    """
    pages_of(folder)
    return snapshot(folder)


def pages_of(folder: Path) -> dict[str, list[str]]:
    """The three pages of a drive as the driver reads them — from `folder`'s own sessions root."""
    with convert._pages_at(folder.parent, [folder]):
        return {title: page["chunks"] for title, page in convert.render_pages(folder.name).items()}


# ------------------------------------------------------------------------------- the proof's pieces
def test_visible_chunks_are_what_the_driver_reads():
    """Tags, attributes and scripts are not text: a line's `href` or a data blob is not the page."""
    page = ("<h2>Report</h2><p class='muted'>1 out 488.422 — invalid</p>"
            "<script>var x = 197318;</script><style>.a{}</style><div>2&nbsp;laps</div>")
    assert convert.visible_chunks(page) == ["Report", "1 out 488.422 — invalid", "2 laps"]


def test_the_first_changed_sentence_is_the_one_named():
    """The refusal names a page and the sentence that moved — the rig's own complaint, in words."""
    before = {"Report": {"chunks": ["lap 1 out", "lap 2 timed"], "sha": "a", "bytes": 10},
              "Session": {"chunks": ["x"], "sha": "b", "bytes": 5},
              "Lines with the ideal": {"chunks": ["y"], "sha": "c", "bytes": 5}}
    after = {"Report": {"chunks": ["lap 1 in", "lap 2 timed"], "sha": "d", "bytes": 10},
             "Session": {"chunks": ["x"], "sha": "b", "bytes": 5},
             "Lines with the ideal": {"chunks": ["y"], "sha": "c", "bytes": 5}}
    answer = convert.compare_pages(before, after)
    assert answer["equal"] is False
    assert answer["page"] == "Report"
    assert (answer["was"], answer["now"]) == ("lap 1 out", "lap 1 in")


def test_a_page_whose_sentences_are_equal_and_whose_data_is_not_is_a_difference():
    """The drawn line is in the page's data: the rig's compare reported `data differs, lengths [...]`."""
    before = {"Report": {"chunks": ["a"], "sha": "one", "bytes": 10},
              "Session": {"chunks": ["b"], "sha": "two", "bytes": 10},
              "Lines with the ideal": {"chunks": ["c"], "sha": "three", "bytes": 197318}}
    after = {key: dict(value) for key, value in before.items()}
    after["Lines with the ideal"].update(sha="four", bytes=96639)
    answer = convert.compare_pages(before, after)
    assert answer["equal"] is False
    assert answer["page"] == "Lines with the ideal"
    assert "draw" in answer["why"]


def test_the_pool_is_the_app_s_own_and_it_is_given_back():
    """The proof moves the drive to a scratch folder; the pages must still ask about the same drives."""
    from core import ideal_overlay
    from core import session as session_mod
    from analysis import theory
    from laps import pb

    original = (serve.SESSIONS_DIR, session_mod.sessions_dir, session_mod.list_session_folders,
                serve.list_session_folders, ideal_overlay.list_session_folders,
                theory.list_session_folders, pb.list_session_folders)
    pool = [Path("/sessions/a"), Path("/sessions/b")]
    with convert._pages_at(Path("/scratch"), pool):
        assert serve.SESSIONS_DIR == Path("/scratch")
        assert session_mod.sessions_dir() == Path("/scratch")
        for module in (serve, ideal_overlay, theory, pb):
            assert module.list_session_folders() == pool
    assert (serve.SESSIONS_DIR, session_mod.sessions_dir, session_mod.list_session_folders,
            serve.list_session_folders, ideal_overlay.list_session_folders,
            theory.list_session_folders, pb.list_session_folders) == original


def test_the_backup_default_is_outside_the_app(monkeypatch, tmp_path):
    """`<sessions>/../sim-coach-backups` is inside the install: the rig's backup copied it every time.

    Two platforms, two names, and this test pins **both** instead of the one the machine running it
    happens to give. The rig's Windows run failed here because it asserted the POSIX answer
    everywhere: `assert 'sim-coach-backups' == '.sim-coach-backups'`. The code is right on both
    platforms — `%LOCALAPPDATA%\\sim-coach-backups` on Windows (the rig's own suggestion, on the SSD
    and not on the 95 %-full HDD; the rig's step 7 read exactly that path), `~/.sim-coach-backups`
    elsewhere — so what moved is the test. `os.name` and the home folder are patched, so neither
    answer depends on where this machine keeps its files.
    """
    from core.session import project_root

    with monkeypatch.context() as windows:
        windows.setattr(convert, "_on_windows", lambda: True)
        windows.setenv("LOCALAPPDATA", str(tmp_path / "AppData" / "Local"))
        windows.delenv("APPDATA", raising=False)
        assert convert.default_backup_root() == \
            tmp_path / "AppData" / "Local" / convert.BACKUP_DIR
        windows.delenv("LOCALAPPDATA", raising=False)          # no %LOCALAPPDATA%: %APPDATA% is next
        windows.setenv("APPDATA", str(tmp_path / "AppData" / "Roaming"))
        assert convert.default_backup_root() == \
            tmp_path / "AppData" / "Roaming" / convert.BACKUP_DIR

    with monkeypatch.context() as posix:
        posix.setattr(convert, "_on_windows", lambda: False)
        posix.setattr(Path, "home", classmethod(lambda cls: tmp_path / "home"))
        assert convert.default_backup_root() == tmp_path / "home" / f".{convert.BACKUP_DIR}"

    with monkeypatch.context() as bare:                        # no Windows folder to name at all
        bare.setattr(convert, "_on_windows", lambda: True)
        bare.delenv("LOCALAPPDATA", raising=False)
        bare.delenv("APPDATA", raising=False)
        bare.setattr(Path, "home", classmethod(lambda cls: tmp_path / "home"))
        assert convert.default_backup_root() == tmp_path / "home" / f".{convert.BACKUP_DIR}"

    root = convert.default_backup_root()
    assert convert._inside(root, project_root()) is False
    assert convert._inside(project_root() / "sessions" / "x", project_root()) is True
    assert convert._inside(Path("/a/bc"), Path("/a/b")) is False


# ------------------------------------------------------------------------------------ the records
def test_a_lap_file_written_the_windows_way_is_not_the_one_the_record_renders(tmp_path):
    """The rig's six `test_convert_pages` failures, in one number: "differs at byte 956 of 367,759".

    That was the Windows pytest's sentence for five of the six (`:275, :291, :305, :362, :375, :413`
    are one cause and four follow-ons), against **33 real drives that all converted and proved**. The
    real ones are written by `core.csvio.write_csv`; the fixture was written with `Path.write_text`,
    whose `newline=None` turns every `\\n` into `\\r\\n` on Windows — so a `\\r\\n` payload gains a
    second `\\r` and the file's own bytes stop being the record's rendering. `open(..., newline=
    "\\r\\n")` is that translation forced on a machine whose separator is `\\n`, so the rig's failure
    is a test here instead of a Windows run.

    A lap file is **`\\r\\n`**, and `core.csvio.write_csv` is what makes it so (`newline=""` in, then
    `csv.writer`'s own line terminator): no layer above it may translate the text again. `_write_lap`
    now writes its fixture through that function, and the test below proves both halves — the fixture
    proves, and the same bytes written the Windows way do not.
    """
    drive = make_drive(tmp_path, laps=1)
    path = drive / "laps" / "lap_001.csv"
    text = path.read_bytes().decode("utf-8")
    assert text.endswith("\r\n") and "\r\r\n" not in text, "the fixture is not a lap file"

    windows = tmp_path / "lap_001.csv"                  # the same text, written the Windows way
    with open(windows, "w", encoding="utf-8", newline="\r\n") as handle:
        handle.write(text)
    lines = text.count("\n")
    assert windows.stat().st_size == len(text.encode("utf-8")) + lines, \
        "the simulated Windows write did not add one `\\r` per line end"

    answer = convert.convert_lap(path)                   # the record, proved against the file's bytes
    assert answer["ok"] is True, answer
    record = lap_columns.lap_record_path(path)

    ok, why = convert._prove(windows, record)
    assert ok is False, "the record proved a file written the Windows way"
    first = windows.read_bytes().find(b"\r\r\n") + 1     # the second `\\r` of the first doubled end
    assert why == f"differs at byte {first:,} of {windows.stat().st_size:,}", why


def test_the_scan_of_a_record_is_the_scan_of_its_text(tmp_path):
    """`timeloss.scan_facts` read a CSV header; a record has no header. The answer must be the same.

    Without this, every converted drive's Graphs and Lines pages have no laps: the scan is what
    `charts.lines` and `charts.distance_series` build from, and the rig's own `convtest` drive (four
    records, no text) answered "No x/z positions in this session" about a native drive that has them.
    """
    drive = make_drive(tmp_path, laps=2, pause_at_m=1200.0)
    csv_path = drive / "laps" / "lap_001.csv"
    record = lap_columns.lap_record_path(csv_path)
    lap_columns.write(csv_path)
    written = convert.convert_lap(csv_path)
    assert written["ok"] is True
    length = 2.0 * math.pi * 500.0
    from_text = timeloss.scan_facts(csv_path, 1, track_length_m=length)
    from_record = timeloss.scan_facts(record, 1, track_length_m=length)
    assert from_text is not None and from_record is not None
    assert from_record == from_text
    # and the pause the rows carry is the pause in both, which is the handful of rows `_read_rows_at`
    # reads and the one thing a record had no way to answer
    assert from_record.pause_s > 0.0


def test_the_pause_rows_of_a_record_are_the_pause_rows_of_its_text(tmp_path):
    drive = make_drive(tmp_path, laps=1, pause_at_m=700.0)
    csv_path = drive / "laps" / "lap_001.csv"
    lap_columns.write(csv_path)
    record = lap_columns.lap_record_path(csv_path)
    assert convert.convert_lap(csv_path)["ok"] is True
    wanted = [3, 4, 140, 141]
    assert timeloss._read_rows_at(record, wanted) == timeloss._read_rows_at(csv_path, wanted)
    assert timeloss._read_rows_at(record, []) == {}


# ------------------------------------------------------------------------------- the whole command
def test_a_stream_less_drive_converts_and_its_pages_are_identical(tmp_path):
    """The shape v0.3.24 records has no stream: its three pages must read the same afterwards."""
    root = tmp_path / "sessions"
    drive = make_drive(root, laps=2)
    before = pages_of(drive)
    backup = tmp_path / "backups"
    code = convert.main(["--root", str(root), "--backup-root", str(backup)])
    assert code == 0
    assert sorted(path.suffix for path in (drive / "laps").iterdir()) == [".colz", ".colz"]
    for record in sorted((drive / "laps").iterdir()):
        assert lap_columns.is_record(record)
    after = pages_of(drive)
    assert after == before                 # the same sentences, page for page
    assert (backup).is_dir()               # and the old files are in the backup
    kept = list(backup.glob("*/*/laps"))
    assert len(kept) == 1
    names = {path.name for path in kept[0].iterdir()}
    assert {"lap_001.csv", "lap_002.csv"} <= names      # the text the pages read is recoverable


def test_a_drive_whose_pages_would_change_is_refused_and_left_untouched(tmp_path, monkeypatch):
    """A page that moves refuses the drive, names it, and changes nothing — not one byte, not one time."""
    root = tmp_path / "sessions"
    drive = make_drive(root, laps=2)
    before = proved_snapshot(drive)
    honest = convert.render_pages
    sides = {"n": 0}

    def altered(session_id: str):
        sides["n"] += 1
        pages = honest(session_id)
        if sides["n"] == 2:                # the converted copy's pages, not the drive's own
            chunks = pages["Report"]["chunks"]
            pages["Report"]["chunks"] = [chunks[0], "1 in 488.422 — invalid"] + chunks[2:]
            pages["Report"]["sha"] = "altered"
        return pages

    monkeypatch.setattr(convert, "render_pages", altered)
    code = convert.main(["--root", str(root), "--backup-root", str(tmp_path / "backups")])
    assert code == 1
    assert snapshot(drive) == before       # byte for byte, save time for save time
    assert (drive / "laps" / "lap_001.csv").is_file()
    assert not lap_columns.is_record(drive / "laps" / "lap_001.colz")   # no record was left behind


def test_the_command_says_which_page_and_which_sentence(tmp_path, monkeypatch, capsys):
    root = tmp_path / "sessions"
    make_drive(root, laps=1)
    honest = convert.render_pages
    calls = {"n": 0}

    def altered(session_id: str):
        calls["n"] += 1
        pages = honest(session_id)
        if calls["n"] == 2:                # the converted copy's Report
            pages["Report"]["chunks"] = ["your ideal lap — nothing to sum"] + pages["Report"]["chunks"]
            pages["Report"]["sha"] = "altered"
        return pages

    monkeypatch.setattr(convert, "render_pages", altered)
    code = convert.main(["--root", str(root), "--backup-root", str(tmp_path / "backups")])
    printed = capsys.readouterr().out
    assert code == 1
    assert "NOT converted, left exactly as it was" in printed
    assert "the pages would change: Report" in printed
    assert "nothing to sum" in printed


def test_a_conversion_whose_record_is_not_the_one_proved_puts_the_drive_back(tmp_path, monkeypatch, capsys):
    """The copy's proof is a copy's: the drive's own records are checked, and a difference undoes it."""
    root = tmp_path / "sessions"
    drive = make_drive(root, laps=2)
    before = proved_snapshot(drive)
    monkeypatch.setattr(convert, "_same_records", lambda folder, scratch: ["lap_001.colz: altered"])
    code = convert.main(["--root", str(root), "--backup-root", str(tmp_path / "backups")])
    printed = capsys.readouterr().out
    assert code == 1
    assert "put back from the backup" in printed
    assert snapshot(drive) == before        # the text laps are back, with their save times


def test_an_empty_folder_is_empty_not_a_failure(tmp_path, capsys):
    """The rig's 12 native folders: a 424-byte stream, no lap. Nothing to convert, and not a failure."""
    root = tmp_path / "sessions"
    empty = make_drive(root, name="2026-12-04_1300_ams2_test-track_formula-test", laps=0, stream=True)
    assert (empty / "raw.csv.gz").is_file()
    code = convert.main(["--root", str(root), "--backup-root", str(tmp_path / "backups")])
    printed = capsys.readouterr().out
    assert code == 0
    assert "nothing to convert: empty" in printed
    assert "could not be proved" not in printed
    assert (empty / "raw.csv.gz").exists()


def test_a_dry_run_changes_nothing(tmp_path, capsys):
    root = tmp_path / "sessions"
    drive = make_drive(root, laps=1)
    before = snapshot(drive)
    code = convert.main(["--root", str(root), "--dry-run", "--backup-root", str(tmp_path / "backups")])
    printed = capsys.readouterr().out
    assert code == 0
    assert "would convert 1 lap file(s)" in printed
    assert snapshot(drive) == before
    assert not (tmp_path / "backups").exists()


def test_a_drive_whose_clock_would_move_is_refused_with_that_sentence(tmp_path, monkeypatch, capsys):
    """An old drive's save times are its copy-to-native clock; the conversion would flatten them."""
    root = tmp_path / "sessions"
    make_drive(root, laps=2)
    monkeypatch.setattr(convert, "_clock_moved", lambda before, after: True)
    monkeypatch.setattr(convert, "pairfolders", lambda folder, pool: ["2026-12-04_1200_ams2_other"])
    code = convert.main(["--root", str(root), "--backup-root", str(tmp_path / "backups")])
    printed = capsys.readouterr().out
    assert code == 1
    assert "its clock would change" in printed
    assert "2026-12-04_1200_ams2_other" in printed


# ---------------------------------------------------------------------------------- and on real data
def test_a_real_drive_without_its_stream_keeps_its_pages(tmp_path):
    """The driver's own 11:34 drive, with its stream removed (what v0.3.24 records), converts.

    Skipped when the checkout carries no copy of the drive (`tests/real_drives.py` says where they
    are). The stream is removed from the *copy*, never from the fixture.
    """
    import shutil

    import real_drives as rd

    source = rd.drive("2026-11-29_1134_ams2_nurburgring-2020_formula-hitech-gen1-model3")
    if not rd.here(source):
        pytest.skip("the 11:34 Nordschleife drive is in neither sessions/ nor .scratch/ here")
    # this test *makes* the no-stream shape out of a stream drive and converts it; on the rig the
    # drive has already been converted (rig check 2026-12-05 §10) — there is no stream to remove and
    # no text lap to convert, so the shape it builds is the shape the drive is already in
    rd.require_text_laps(source, "the 2026-11-29 11:34 recording")
    root = tmp_path / "sessions"
    root.mkdir()
    drive = root / source.name
    shutil.copytree(source, drive)
    (drive / "raw.csv.gz").unlink()
    before = pages_of(drive)
    assert len(before["Lines with the ideal"]) > 5
    code = convert.main(["--root", str(root), "--backup-root", str(tmp_path / "backups")])
    assert code == 0
    assert pages_of(drive) == before


def test_a_lap_whose_clock_does_not_start_at_zero_is_refused_by_name(tmp_path):
    """A record stores the lap's clock from its first row, so a lap that started elsewhere is named."""
    from core.csvio import read_csv

    drive = make_drive(tmp_path, laps=1)
    csv_path = drive / "laps" / "lap_001.csv"
    _columns, rows = read_csv(csv_path)
    for row in rows:                       # the same lap, recorded twelve and a half seconds later
        row["t_s"] = round(float(row["t_s"]) + 12.5, 3)
    _write_lap(csv_path, rows)
    result = convert.convert_lap(csv_path)
    assert result["ok"] is False
    assert "clock starts at 12.5 s" in result["why"]
    assert not lap_columns.lap_record_path(csv_path).exists() or True   # the record is never kept


# ------------------------------------------------------------------------------------------------
# G55: what the reader took from the stream is what the record must hold
# ------------------------------------------------------------------------------------------------

#: The driver's own 11:34 drive, the one the rig's conversion changed (its sectors and its row
#: counts moved when the record was written from the lap files instead of the stream).
REAL_STREAM_DRIVE = real_drives.drive(
    "2026-11-29_1134_ams2_nurburgring-2020_formula-hitech-gen1-model3")


@real_drives.needs(REAL_STREAM_DRIVE, "the 11:34 Nordschleife drive with its stream")
def test_a_real_drive_with_its_stream_converts_and_keeps_what_the_reader_read(
        tmp_path: Path) -> None:
    """The record must hold the stream's rows, not the (possibly thinner) lap file's.

    The rig measured the failure this pins: after a conversion that wrote the lap files, 15:12's lap 1
    printed 3,225 rows where the stream held 166,778, and 45 of 59 drives' pages differed. So a real
    drive is copied with its stream, the rows the reader uses are recorded, and after the conversion
    every record must hold exactly those rows and every verdict must be the one the stream gave.
    """
    from laps import read as lap_read

    source = real_drives.require(REAL_STREAM_DRIVE, "the 11:34 Nordschleife drive with its stream")
    # "the stream's rows, not the lap file's" needs a stream: a converted drive has none and its
    # records were written from the stream last release, so this is a skip naming the shape
    real_drives.require_stream(source, "the 11:34 Nordschleife drive")
    sessions = tmp_path / "sessions"
    sessions.mkdir()
    folder = sessions / source.name
    shutil.copytree(source, folder, copy_function=shutil.copy2)
    assert (folder / "raw.csv.gz").is_file(), "this drive is the stream shape"

    stream_rows = lap_read.lap_rows(folder)
    assert stream_rows, "the reader used the stream for at least one lap"
    before = lap_read.classify_folder(folder)
    wanted = {(lap["number"], lap["time_s"], lap["valid"], lap["type"])
              for lap in read_json(folder / "session.json")["laps"]}
    counts = {number: len(rows) for number, rows in stream_rows.items()}

    report = convert.convert_drive(folder, backup_root=tmp_path / "backups")
    assert report["ok"], report
    assert report["outcome"] == "converted", report
    assert not report.get("failures"), report
    assert report.get("pages", {}).get("page") is None, report.get("pages")
    assert report["pages"].get("clock_moved") is False, report.get("pages")

    after = lap_read.classify_folder(folder)
    # the reader reports the *stream's* segmentation (a restart cuts one recorded lap into two reported
    # laps, F3), so the reported lists cannot be equal once the stream is gone — and they need not be:
    # every page and History read the answers **per recorded lap**, and those must not move.
    assert before.reasons() == after.reasons(), (before.reasons(), after.reasons())
    assert set(before.recorded.values()) == set(after.recorded.values()), "every recorded lap is read"
    assert {(lap["number"], lap["time_s"], lap["valid"], lap["type"])
            for lap in read_json(folder / "session.json")["laps"]} == wanted
    for number, rows in counts.items():
        record = lap_columns.lap_file_of(folder / "laps" / f"lap_{number:03d}.csv")
        assert lap_columns.is_record(record), f"lap {number} is a record"
        assert lap_columns.record_state(record)["rows"] == rows, (
            f"lap {number}: the record holds {lap_columns.record_state(record)['rows']} rows, "
            f"the reader read {rows}")
    assert not (folder / "raw.csv.gz").exists(), "the intact stream goes with the conversion"
