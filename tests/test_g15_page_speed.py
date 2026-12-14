"""G15 — page speed: the first page after start-up, and the run page while driving.

The rig (2026-11-30 rig check §2) has 17 sessions, 661 MB. `/` and `/history` asked
`core.session.summary()` for every folder on disk, which is a lean read of every recording until
each one has been read once: **37 s on every load** in v0.3.7, and L12 made the repeat loads 0.03 s
but left the first load after start-up at 37 s — the exact page `start.bat` opens, in the process
that records, once per reload while driving.

Two things are tested here, and they are the two the fix claims:

* **the run page shows the drives of this run and reads no other folder** — a folder it does not
  show is not opened at all, so its cost cannot be on the way to the driver's screen;
* **a finished folder is read once, not once per start-up** — the answer is kept in
  `core.verdicts`' store under the folder's identity, so the page after a restart is a few small
  JSON reads, and the start-up sweep that fills it runs in a background thread the page never waits
  for.

The fixture is 17 real session folders written by `ingest.synthetic` (the recordings in `.scratch/`
are used where they exist, but they are 380 MB and not shipped, so they cannot be the fixture every
run depends on). "Reads no lap files" is measured by counting the folder classifications each
request causes, not by timing it.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest
from real_drives import drive
from fastapi.testclient import TestClient

import laps.read as laps_read
from core import serve
from core import session as session_mod
from core import verdicts
from ingest.synthetic import SyntheticTrack, write_session
from laps import facts

REPO = Path(__file__).resolve().parents[1]
FOLDERS = 17

#: The real recordings this machine has (`sessions/` on the rig, `.scratch/` here): read where they
#: exist — `tests/real_drives.py` decides which copy that is.
REAL = (
    drive("2026-11-30_0014_ams2_imolaams2_formula-hitech-gen1-model3-3"),
    drive("2026-11-29_1134_ams2_nurburgring-2020_formula-hitech-gen1-model3"),
)


# ---------------------------------------------------------------------------------------- fixtures
@pytest.fixture()
def store(tmp_path):
    """A verdict store of its own, so a test never reads or writes the tree's `.cache`.

    **Two stores now, not one** (v0.3.34, A2's second run): `core.verdicts` is the page's own JSON
    cache, and `laps.facts` keeps each lap's **verdict** in the drive's container beside its facts
    (`laps.facts.write_verdicts`, kind `VERDICT`). The second one is the one that survives a restart,
    so a test that is about *the first read of a folder* has to start with it empty — otherwise the
    number of reads it counts is a fact about which test ran first, not about the page. That is
    exactly what happened when the store was merged: this file's own
    `test_the_run_page_is_fast_with_a_folder_it_does_show` filled one container, and History's first
    visit then read 16 folders where this file expected 17.
    """
    verdicts.set_directory(tmp_path / "verdicts")
    verdicts.clear()
    facts.set_directory(tmp_path / "facts")
    laps_read.clear_cache()
    yield verdicts.directory()
    verdicts.forget()
    verdicts.set_directory(None)
    facts.set_directory(None)
    laps_read.clear_cache()


@pytest.fixture(scope="module")
def sessions_dir(tmp_path_factory) -> Path:
    """17 session folders: a whole rig's History page, small enough to build in a test."""
    base = tmp_path_factory.mktemp("sessions")
    for index in range(FOLDERS):
        track = SyntheticTrack(f"Ring {index:02d}", "GP", 1_400.0, index + 1, corners=8,
                               corner_radius_m=25.0)
        write_session(base, track, laps=2, hz=20.0)
    folders = [path for path in base.iterdir() if (path / "session.json").is_file()]
    assert len(folders) == FOLDERS, [path.name for path in folders]
    return base


@pytest.fixture()
def reads(monkeypatch):
    """Count the folder classifications a request causes — one per lean read of a folder."""
    counter = {"n": 0, "delay_s": 0.0}
    original = laps_read._classify_folder

    def counted(root, thresholds, *, lean=False, keep_rows=False):
        counter["n"] += 1
        if counter["delay_s"]:
            time.sleep(counter["delay_s"])
        return original(root, thresholds, lean=lean, keep_rows=keep_rows)

    monkeypatch.setattr(laps_read, "_classify_folder", counted)
    return counter


@pytest.fixture()
def client(sessions_dir, monkeypatch):
    monkeypatch.setattr(serve, "SESSIONS_DIR", sessions_dir)
    return TestClient(serve.app)


# ------------------------------------------------------- the run page: no other folder is opened
def test_the_run_page_reads_no_old_folder(client, store, reads) -> None:
    """`/` shows this run's drives; with no drive in this run it must not read a single folder."""
    reads["delay_s"] = 0.5              # 17 folders would be 8.5 s if the page read them
    started = time.monotonic()
    page = client.get("/")
    elapsed = time.monotonic() - started
    assert page.status_code == 200
    assert reads["n"] == 0, "the run page read an older folder"
    assert elapsed < 2.0, f"the run page waited {elapsed:.2f} s for folders it does not show"
    assert "No drive yet in this run" in page.text


def test_the_run_page_is_fast_with_a_folder_it_does_show(sessions_dir, store, reads,
                                                         monkeypatch) -> None:
    """The drives of this run *are* summarised — and only those."""
    folder = next(path for path in sorted(sessions_dir.iterdir())
                  if (path / "session.json").is_file())
    monkeypatch.setattr(serve, "SESSIONS_DIR", sessions_dir)
    monkeypatch.setattr(serve, "service_state",
                        lambda: {"recording": False, "run_sessions": [folder.name]})
    client = TestClient(serve.app)
    page = client.get("/")
    assert page.status_code == 200
    assert folder.name in page.text
    assert f"History — {FOLDERS} session(s) on disk" in page.text, \
        "the count of sessions on disk comes from the listing and is still right"
    assert reads["n"] == 1, f"the run page read {reads['n']} folders, expected only the shown one"


# --------------------------------------------------- a finished folder is read once, not per start
def _sections(page: str) -> dict[str, str]:
    """History's per-session blocks, keyed by the session id each one is introduced with.

    `core.serve._session_blocks` opens every drive with `<section class="session"
    data-session="<id>">`, which is the one anchor a test can hang "this drive's row is on the page,
    and it is this drive's row" on. Sliced rather than parsed: the page is the app's own HTML and a
    parser here would be a second opinion about it.
    """
    blocks: dict[str, str] = {}
    parts = page.split('<section class="session" data-session="')
    for part in parts[1:]:
        name, _, rest = part.partition('"')
        blocks[name] = rest
    return blocks


def test_history_reads_every_folder_once_then_nothing(client, sessions_dir, store, reads) -> None:
    """An empty store: one lean read a folder, then none — and **every row the reader has**.

    **This test used to be `assert reads["n"] == FOLDERS` and nothing else** (v0.3.33 and before).
    That number was a statement about the *old* way the page got its answer — one lean read of every
    folder on every start-up (29.7 s for the 37-drive pool on this machine, 39.2 s on the rig) — not
    about the answer. Since v0.3.34 the answer is made once and kept in the drive's own container
    (`laps.facts.write_verdicts`, kind `VERDICT`, beside the lap's facts), so how many folders a
    render opens is a fact about the **store**: a folder the sweep, the run page or an earlier test
    has already read is not read again, and demanding 17 here made the file fail on the order its
    own tests ran in. (That is not a theory: merged as it stood, this assertion read 16 because
    `test_the_run_page_is_fast_with_a_folder_it_does_show` above had filled one container.)

    So the read count is kept for the one case where it *is* the property — an empty store must
    read every folder, and must never answer a folder from nothing — and the page is then guarded
    for what a driver is owed: every session on disk is a block on the page, every block carries
    every lap the reader answers for, each lap's type is its row's, and the next visit reads nothing.
    The page's *bytes* are compared against a from-scratch render in
    `test_the_stored_answer_is_the_page_without_a_store` below.
    """
    first = client.get("/history")
    assert first.status_code == 200
    assert reads["n"] == FOLDERS, (
        f"{reads['n']} folder reads for {FOLDERS} folders on an empty store: a folder with nothing "
        f"stored must be read, never answered from nothing")

    blocks = _sections(first.text)
    assert len(blocks) == FOLDERS, f"{len(blocks)} session blocks on the page, expected {FOLDERS}"
    for folder in sorted(sessions_dir.iterdir()):
        if not (folder / "session.json").is_file():
            continue
        answer = session_mod.summary(folder)
        assert answer["lap_source"] == "reader", f"{folder.name}: {answer['lap_source']}"
        block = blocks.get(folder.name)
        assert block is not None, f"{folder.name} is not a row on History"
        assert f"delete single laps ({len(answer['lap_details'])} laps)" in block, \
            f"{folder.name}: History does not list every lap the reader answered for"
        for row in answer["lap_details"]:
            assert f"<td>{row['type']}</td>" in block, \
                f"{folder.name} lap {row.get('number')}: History prints no '{row['type']}' row"

    before = reads["n"]
    second = client.get("/history")
    assert reads["n"] == before, "the second History read a lap file again"
    assert second.text == first.text, "the second render differs from the first"

    before = reads["n"]
    client.get("/")
    assert reads["n"] == before, "the run page re-read a folder"


def test_a_restart_does_not_read_the_folders_again(client, sessions_dir, store, reads,
                                                   monkeypatch) -> None:
    """What start.bat does: the process ends, the next one opens the browser on `/`.

    **The store that makes this true is now the drive's own** (v0.3.34, A2's second run). The JSON
    cache `core.verdicts` belongs to the process' store and is dropped here (`verdicts.forget()`) and
    the in-memory cache with it; what a page finds then is `laps.facts.read_verdicts` — a record in
    the drive's container, written when the drive was read once, keyed on `session.json`'s own
    `(size, mtime_ns)` and on each lap file's. So the page is not only fast, it has read no row:
    every row source is made to **refuse** below, and a page that still parsed a row would say so in
    one sentence instead of quietly costing ten seconds.
    """
    first = client.get("/history")
    assert store.is_dir() and len(list(store.glob("*.json"))) >= FOLDERS

    # a restart: no in-memory answer, no `core.verdicts`, the containers on disk untouched
    laps_read.clear_cache()
    verdicts.forget()
    before_store = {path: (path.stat().st_size, path.stat().st_mtime_ns)
                    for path in facts.directory().rglob("*.scb")}
    assert len(before_store) >= FOLDERS, f"only {len(before_store)} containers were written"
    before = reads["n"]

    def refuse(*args, **kwargs):
        raise AssertionError("a stored verdict must be read, not worked out")

    monkeypatch.setattr(laps_read, "_classify_folder", refuse)
    monkeypatch.setattr(laps_read, "_read_stream", refuse)
    monkeypatch.setattr(laps_read, "_lean_lap", refuse)
    monkeypatch.setattr(laps_read, "_file_laps", refuse)

    again = client.get("/history")
    assert reads["n"] == before, "a restart read the folders again instead of the stored verdicts"
    assert again.text == first.text, "the stored answer is not the answer History printed"
    after_store = {path: (path.stat().st_size, path.stat().st_mtime_ns)
                   for path in facts.directory().rglob("*.scb")}
    assert after_store == before_store, "the page rewrote a container it had already filled"


def test_the_start_up_sweep_fills_the_store_while_the_page_is_free(client, store, reads) -> None:
    reads["delay_s"] = 0.3
    thread = serve.start_warm_verdicts()
    started = time.monotonic()
    client.get("/")
    elapsed = time.monotonic() - started
    assert elapsed < 1.5, f"the run page waited {elapsed:.2f} s for the sweep"
    thread.join(timeout=120)
    assert not thread.is_alive(), "the sweep did not finish"
    assert reads["n"] == FOLDERS, f"the sweep read {reads['n']} folders, expected {FOLDERS}"
    assert len(list(store.glob("*.json"))) >= FOLDERS

    before = reads["n"]
    assert client.get("/history").status_code == 200
    assert reads["n"] == before, "History read a folder the sweep had already answered"

    # **the second sweep reads no folder** (v0.3.34, A2's second run; the McMaster rule): the answer
    # was made once, so a sweep over a filled store has nothing to work out — and rewrites no
    # container. `verdicts.forget()` and `clear_cache()` first, so the thing that answers is the
    # drive's own container and not this process' memory or `core.verdicts`' JSON. The count
    # asserted below is the fixture's `_classify_folder` counter (`reads`), which is a real read;
    # `warm_verdicts`'s own `"read"` counts the folders it *summarised*, which is the old name from
    # when `core.verdicts` was the only store and stays what it is.
    verdicts.forget()
    laps_read.clear_cache()
    containers = {path: (path.stat().st_size, path.stat().st_mtime_ns)
                  for path in facts.directory().rglob("*.scb")}
    before = reads["n"]
    serve.warm_verdicts(serve.list_session_folders(serve.SESSIONS_DIR))
    assert reads["n"] == before, "the sweep over a filled store read a folder again"
    assert {path: (path.stat().st_size, path.stat().st_mtime_ns)
            for path in facts.directory().rglob("*.scb")} == containers, \
        "the second sweep rewrote answers nothing had changed"


# ------------------------------------------- the store never changes what a page says, never lies
def test_the_stored_answer_is_the_page_without_a_store(sessions_dir, store, reads,
                                                       monkeypatch) -> None:
    """The fix is a cache: with it and without it, the same HTML, byte for byte.

    **Both stores are dropped for the second render** (v0.3.34, A2's second run): `core.verdicts` is
    one, and the drive's own container (`laps.facts`) is the other. Pointing only the first at an
    empty folder — as this did while the container store did not exist — would leave the containers
    in place and compare the stored page against itself.
    """
    monkeypatch.setattr(serve, "SESSIONS_DIR", sessions_dir)
    client = TestClient(serve.app)
    with_store = client.get("/history").text

    verdicts.set_directory(sessions_dir.parent / "no-verdicts")
    verdicts.clear()
    facts.set_directory(sessions_dir.parent / "no-facts")
    laps_read.clear_cache()
    without_store = client.get("/history").text
    assert with_store == without_store


def test_a_folder_that_changed_is_read_again(tmp_path, store, reads) -> None:
    """A delete or a new lap rewrites `session.json`; the old answer must not survive it."""
    base = tmp_path / "sessions"
    folder = write_session(base, SyntheticTrack("Changed Ring", "GP", 1_400.0, 3, corners=8,
                                                corner_radius_m=25.0), laps=2, hz=20.0)
    first = session_mod.summary(folder)
    assert first["lap_source"] == "reader"
    assert session_mod.stored_answer(folder) is not None

    payload = json.loads((folder / "session.json").read_text(encoding="utf-8"))
    payload["laps"][0]["reason"] = "deleted, the driver removed this lap"
    (folder / "session.json").write_text(json.dumps(payload), encoding="utf-8")

    assert session_mod.stored_answer(folder) is None, "an unchanged record answered for a new file"
    changed = session_mod.summary(folder)
    verdicts.set_directory(tmp_path / "fresh")
    laps_read.clear_cache()
    assert changed == session_mod.summary(folder), "the stored answer is not what a reader says"


def test_a_folder_still_being_recorded_is_not_stored(tmp_path, store) -> None:
    """A live folder's answer comes from `session.json` and changes at every lap — never stored."""
    base = tmp_path / "sessions"
    folder = write_session(base, SyntheticTrack("Live Ring", "GP", 1_400.0, 4, corners=8,
                                                corner_radius_m=25.0), laps=2, hz=20.0)
    (folder / "session.inprogress").write_text("", encoding="utf-8")
    entry = session_mod.summary(folder)
    assert entry["lap_source"] == "session.json"
    assert session_mod.stored_answer(folder) is None
    assert not list(store.glob("*.json"))


def test_the_sweep_leaves_a_live_folder_alone(tmp_path, store) -> None:
    """The start-up sweep skips the drive being recorded and keeps a delete out of the store."""
    base = tmp_path / "sessions"
    done = write_session(base, SyntheticTrack("Done Ring", "GP", 1_400.0, 5, corners=8,
                                              corner_radius_m=25.0), laps=2, hz=20.0)
    live = write_session(base, SyntheticTrack("Live Ring", "GP", 1_400.0, 6, corners=8,
                                               corner_radius_m=25.0), laps=2, hz=20.0)
    (live / "session.inprogress").write_text("", encoding="utf-8")
    (base / "2026-01-01_0000_ams2_gone").mkdir()          # a folder with no session at all
    result = serve.warm_verdicts(serve.list_session_folders(base))
    assert result == {"read": 1, "stored": 0, "skipped": 1}, result
    assert session_mod.stored_answer(done) is not None
    assert not list(store.glob("*.json")) or \
        [json.loads(path.read_text(encoding="utf-8"))["folder"] for path in store.glob("*.json")] == [str(done)]


# --------------------------------------------------------------- the real recordings in this tree
@pytest.mark.parametrize("folder", [path for path in REAL if path.is_dir()],
                         ids=lambda path: path.name.split("_", 3)[-1])
def test_a_real_folder_answers_the_same_from_the_store(folder: Path, store) -> None:
    """The Imola native and the 1134 Nordschleife drives: stored answer == a fresh read."""
    fresh = session_mod.summary(folder)
    assert fresh["lap_source"] == "reader"
    assert session_mod.stored_answer(folder) is not None

    laps_read.clear_cache()
    verdicts.forget()
    from_store = session_mod.summary(folder)
    assert from_store == fresh
    assert [row["type"] for row in from_store["lap_details"]] == \
        [row["type"] for row in fresh["lap_details"]]
