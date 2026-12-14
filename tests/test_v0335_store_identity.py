"""The store's migration to identity names: moved, never redone (v0.3.35, the rig's install).

The rig's 86 containers live under **path-hash** names. v0.3.35 names a store by the drive's identity, so
an install must **rename** those folders — with the record hashes compared before and after — and the first
warm-up must not redo a single stored answer.
"""
from __future__ import annotations

import hashlib
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "tools"))

import store_identity  # noqa: E402
from ingest.synthetic import SyntheticTrack, write_session  # noqa: E402
from laps import factstore, facts  # noqa: E402


@pytest.fixture()
def drive(tmp_path):
    track = SyntheticTrack("V0335 Identity Ring", "GP", 1_400.0, 5, corners=8, corner_radius_m=25.0)
    folder = write_session(tmp_path / "sessions", track, laps=2, hz=20.0)
    facts.of_folder(folder)
    return folder


@pytest.fixture()
def own_store(tmp_path):
    """A store of this test's own: `--cleanup` walks the **whole** store, so a shared one would count
    every other test's folders and the report would never be the three the test made."""
    previous = facts.directory()
    facts.set_directory(tmp_path / "store")
    facts.forget(memory_only=True)
    yield tmp_path / "store"
    facts.forget(memory_only=True)
    facts.set_directory(previous)


def _old_name(folder: Path) -> str:
    """The name v0.3.34 gave this drive: the hash of its path string."""
    return f"{folder.name}-{hashlib.sha1(str(folder).encode('utf-8')).hexdigest()[:10]}"


def test_an_old_path_hash_folder_is_renamed_and_its_records_kept(drive, tmp_path) -> None:
    want = facts.directory() / facts.drive_identity(drive)
    old = facts.directory() / _old_name(drive)
    want.rename(old)                       # as v0.3.34 left it; the identity folder is empty
    assert not want.exists() and old.is_dir()
    before = facts._inventory(old)
    assert before, "the drive has no records; the test would prove nothing"
    report = facts.adopt_identity(drive)
    assert report["moved"] is True, report
    assert want.is_dir() and not old.exists()
    assert facts._inventory(want) == before, "the migration changed a record"


def test_a_second_adoption_moves_nothing(drive) -> None:
    want = facts.directory() / facts.drive_identity(drive)
    old = facts.directory() / _old_name(drive)
    want.rename(old)
    facts.adopt_identity(drive)
    before = facts._inventory(want)
    assert facts.adopt_identity(drive) == {"moved": False, "merged": False, "kept": [], "records": 0,
                                            "reason": "nothing under the old name"}
    assert facts._inventory(want) == before


def test_the_tool_reports_a_drive_that_still_answers_from_an_old_name(drive, tmp_path) -> None:
    want = facts.directory() / facts.drive_identity(drive)
    old = facts.directory() / _old_name(drive)
    want.rename(old)
    assert store_identity.main(["--verify", "--pool", str(drive.parent)]) == 1
    assert store_identity.main(["--adopt", "--pool", str(drive.parent)]) == 0
    assert store_identity.main(["--verify", "--pool", str(drive.parent)]) == 0


def test_adopt_all_moves_the_whole_pool_in_one_pass(tmp_path) -> None:
    """v0.3.35, the driver's point: the app adopts **every** drive before a page or the sweep runs.

    Doing it as the sweep reaches each drive leaves a window in which an early page asks for the identity
    name, finds nothing, and builds the answer again — or writes a second folder.
    """
    track = SyntheticTrack("V0335 Pool Ring", "GP", 1_400.0, 5, corners=8, corner_radius_m=25.0)
    folded = []
    for _ in range(3):
        folder = write_session(tmp_path / "sessions", track, laps=1, hz=20.0)
        facts.of_folder(folder)
        want = facts.directory() / facts.drive_identity(folder)
        old = facts.directory() / _old_name(folder)
        want.rename(old)
        folded.append((folder, old, facts._inventory(old)))
    summary = facts.adopt_all(tmp_path / "sessions")
    assert summary["drives"] == 3 and summary["moved"] == 3, summary
    assert summary["left"] == [], summary
    for folder, old, before in folded:
        want = facts.directory() / facts.drive_identity(folder)
        assert want.is_dir() and not old.exists()
        assert facts._inventory(want) == before
    assert facts.adopt_all(tmp_path / "sessions")["moved"] == 0, "a second start moved something again"


def _adopt_in_a_child(pool: Path, store: Path) -> dict:
    """Run `adopt_all` in a **separate process**, the way two windows start seconds apart.

    The store is **named to the child**, not left to `SIMCOACH_STATE_ROOT`: the parent's
    `facts.directory()` is a module global that a test in the same worker may have pointed somewhere
    else, and then the parent would set a drive up in one store while the children adopted the
    environment's — four drives, `moved: 0`, and a failure that names nothing. (That is the shape of
    the twice-seen full-run failure of this test; the child now adopts exactly the store the caller
    built.) A window at start-up has no such split: it reads the one default.
    """
    import json
    import os
    import subprocess
    import sys

    script = (
        "import json, sys\n"
        "sys.path.insert(0, %r)\n"
        "from pathlib import Path\n"
        "from laps import facts\n"
        "facts.set_directory(Path(%r))\n"
        "print(json.dumps(facts.adopt_all(Path(%r))))\n"
    ) % (str(REPO), str(store), str(pool))
    try:
        done = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True,
                              encoding="utf-8", env={**os.environ}, timeout=300)
    except subprocess.TimeoutExpired as exc:
        #: a child that never answered is the fault this test is looking for, so it is reported with
        #: what it printed: the store it was adopting, and anything it said before it stopped.
        raise AssertionError(
            f"the child adopting {pool} did not finish in 300 s (start-up wait is "
            f"{facts.ADOPT_WAIT_S:.0f} s, stall {facts._AdoptLock.STALL_S:.0f} s); "
            f"stdout={exc.stdout!r} stderr={exc.stderr!r}") from exc
    assert done.returncode == 0, (
        f"the child adopting {pool} exited {done.returncode}\n"
        f"--- stdout ---\n{done.stdout[-4000:]}\n--- stderr ---\n{done.stderr[-4000:]}")
    return json.loads(done.stdout.strip().splitlines()[-1])


def test_the_holder_says_how_far_it_has_moved(tmp_path) -> None:
    """A rename is invisible in a folder count, so the holder writes its own number (v0.3.35).

    `_progress` counted folders carrying a `drive.json` — and an adoption **renames** one such folder
    into another, so the count is the same before and after every rename. A waiter therefore could not
    tell a working holder from a stuck one and fell back to `STALL_S` (60 s) whatever the store was
    doing, which is the opposite of the rule: a holder that is working is waited for however long it
    takes. The holder now says its count in the lock and the waiter reads it.
    """
    store = tmp_path / "store"
    store.mkdir()
    holder = facts._AdoptLock(store)
    assert holder.acquire(wait_s=1.0), "the lock could not be taken on an empty store"
    try:
        assert holder._progress() == 0, "an empty store is at nought drives"
        holder.moved(7)
        assert holder._holder() is not None and holder._holder()[2] == 7, holder._holder()
        assert holder._progress() == 7, "the holder's own count is not what the waiter watches"
    finally:
        holder.release()
    assert not (store / ".identity.lock").exists(), "the lock outlived its holder"


def test_two_processes_starting_together_do_not_race_over_one_store(tmp_path, own_store) -> None:
    """Both windows run the start-up seconds apart (v0.3.35, the driver's point).

    Only one process may rename; the other **waits** for it and then serves pages over a store that is
    already in place. A race would be a store that vanishes between one process's listing and its read.
    """
    import threading

    track = SyntheticTrack("V0335 Two Ring", "GP", 1_400.0, 5, corners=8, corner_radius_m=25.0)
    for _ in range(4):
        folder = write_session(tmp_path / "sessions", track, laps=1, hz=20.0)
        facts.of_folder(folder)
        want = facts.directory() / facts.drive_identity(folder)
        want.rename(facts.directory() / _old_name(folder))
    pool = tmp_path / "sessions"
    store = own_store
    results: list[dict] = []
    errors: list[BaseException] = []

    def run() -> None:
        #: a thread's exception is otherwise only a printed trace and the assertion below reports a
        #: count (`1`) without the cause — this test failed twice in full runs and said nothing
        try:
            results.append(_adopt_in_a_child(pool, store))
        except BaseException as exc:                    # noqa: BLE001 - reported, then re-raised
            errors.append(exc)

    threads = [threading.Thread(target=run) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=300)
    assert not errors, [f"{type(error).__name__}: {error}" for error in errors]
    assert len(results) == 2, results
    moved = sum(1 for result in results if result["moved"])
    assert moved >= 1, (
        f"neither start-up moved a drive: {results}. `by_another` means the lock was held by another "
        f"process; `drives` 0 means the pool was not seen; `left` names what could not be accounted for")
    #: every drive answers from its identity folder afterwards, whichever process did the renaming
    for folder in [path for path in pool.iterdir() if path.is_dir()]:
        assert (facts.directory() / facts.drive_identity(folder)).is_dir(), folder.name
        assert not (facts.directory() / _old_name(folder)).exists(), folder.name


def test_a_child_adopts_the_store_the_caller_named(tmp_path, own_store, monkeypatch) -> None:
    """The shape of this test's twice-seen full-run failure, made reproducible.

    A child process reads `SIMCOACH_STATE_ROOT`; the parent reads `facts.directory()`, a module global
    a test in the same worker can leave pointed at a folder of its own. Two stores, four drives set up
    in one of them, and both children answer `{"drives": 4, "moved": 0, "left": ["… nothing under the
    old name"]}` — a failure that names no cause, exactly what the full runs printed. The child is
    handed the store it must adopt, so the two cannot disagree.
    """
    elsewhere = tmp_path / "somewhere-else" / ".cache" / "facts"
    elsewhere.mkdir(parents=True)                       # a store the child can lock, as in a real run
    monkeypatch.setenv("SIMCOACH_STATE_ROOT", str(tmp_path / "somewhere-else"))
    track = SyntheticTrack("V0335 Named Store Ring", "GP", 1_400.0, 5, corners=8, corner_radius_m=25.0)
    folder = write_session(tmp_path / "sessions", track, laps=1, hz=20.0)
    facts.of_folder(folder)
    old = facts.directory() / _old_name(folder)
    (facts.directory() / facts.drive_identity(folder)).rename(old)
    result = _adopt_in_a_child(tmp_path / "sessions", own_store)
    assert result["moved"] == 1, result
    assert (own_store / facts.drive_identity(folder)).is_dir()
    assert not old.exists()
    assert list(elsewhere.iterdir()) == [], "the child adopted the environment's store, not the named one"


def test_a_drive_with_several_old_folders_is_merged_into_one_and_loses_nothing(tmp_path) -> None:
    """The rig's point: "named for the merge" would mean the app rebuilds that drive until it runs.

    So the start-up pass **unions** the records: every key the identity folder lacks is taken from a
    donor, a key two donors agree on is taken once, and a key they disagree on is a conflict. Nothing is
    deleted here — the donors wait for the cleanup pass.

    **A carried record must still be this lap's record.** The donors are made the way v0.3.34 left them,
    by copying the container and keeping one lap's bytes, so their keys are the real ones. The merge must
    write those keys back: a record stored under key `(0, 0)` is a record no reader matches to its lap,
    which is a merge that added two copies and lost both.
    """
    from laps import factstore

    track = SyntheticTrack("V0335 Fold Ring", "GP", 1_400.0, 5, corners=8, corner_radius_m=25.0)
    folder = write_session(tmp_path / "sessions", track, laps=2, hz=20.0)
    facts.of_folder(folder)
    want = facts.directory() / facts.drive_identity(folder)
    container = factstore.container_path(want)
    #: the drive as an install that moved leaves it: **no identity folder**, two old ones, one lap each
    for number, tag in ((1, "a"), (2, "b")):
        donor = facts.directory() / f"{folder.name}-{tag * 10}"
        donor.mkdir(parents=True)
        factstore.replace_many(factstore.container_path(donor),
                               [(factstore.FACTS, number, *_one_lap(container, number))])
    import shutil

    shutil.rmtree(want)
    facts.forget(memory_only=True)
    report = facts.merge_drive(folder)
    assert report["stale"] == [], report
    assert report["conflicts"] == [], report
    assert report["added"] == 2, report
    assert set(facts._inventory(want)) == {(factstore.FACTS, 1), (factstore.FACTS, 2)}
    #: the page's own question: is this lap's record in the store, **for this lap file**?
    for number, path in facts.laps_of(folder).items():
        assert facts.read(path) is not None, f"lap {number} was carried and answers nothing"


def _one_lap(container: Path, number: int):
    """`(stamp, payload, key)` of one lap's facts record — the donor's, key and all."""
    from laps import factstore

    found = factstore.load_all_keys(container, kind=factstore.FACTS)[number]
    return (found[0], found[2], found[1])


def test_a_donor_made_from_an_older_version_of_a_lap_supplies_nothing_and_the_lap_is_measured_again(
        tmp_path) -> None:
    """The driver's rule, word for word: *"A donor made from an older version of a lap must not supply
    stale answers."*

    The lap is changed after the donor was written (its mtime is the file's identity, so any rewrite is a
    new fingerprint), so the donor's record is not this lap's — it is named in `stale`, **not** merged,
    and the lap is measured again from the file it is now. The drive is left with no gap, and the report
    says which lap it was.
    """
    import os
    import shutil

    from laps import factstore

    track = SyntheticTrack("V0335 Stale Ring", "GP", 1_400.0, 5, corners=8, corner_radius_m=25.0)
    folder = write_session(tmp_path / "sessions", track, laps=2, hz=20.0)
    facts.of_folder(folder)
    want = facts.directory() / facts.drive_identity(folder)
    container = factstore.container_path(want)
    for number, tag in ((1, "a"), (2, "b")):
        donor = facts.directory() / f"{folder.name}-{tag * 10}"
        donor.mkdir(parents=True)
        factstore.replace_many(factstore.container_path(donor),
                               [(factstore.FACTS, number, *_one_lap(container, number))])
    gone = facts.laps_of(folder)[1]
    stamp = gone.stat()
    os.utime(gone, ns=(stamp.st_atime_ns, stamp.st_mtime_ns + 1_000_000))
    shutil.rmtree(want)
    facts.forget(memory_only=True)
    report = facts.merge_drive(folder)
    assert any("lap 1" in line for line in report["stale"]), report
    assert report["recomputed"] == [1], report
    assert report["open"] == [], report
    assert report["added"] == 1, report                  # lap 2's record is still this lap's
    assert set(facts._inventory(want)) == {(factstore.FACTS, 1), (factstore.FACTS, 2)}
    for number, path in facts.laps_of(folder).items():
        assert facts.read(path) is not None, f"lap {number} answers nothing after the merge"


def test_a_record_two_folders_disagree_on_is_a_conflict_and_is_not_resolved(tmp_path) -> None:
    """Two donors holding **different** records for one lap are not resolved by picking one.

    Both records are this lap's files' own (the key is the lap file's fingerprint), so the freshness rule
    does not settle which is right: the only honest answer is the lap file, and the lap is measured again
    from it. The disagreement is reported, and the drive is left with no gap.
    """
    from laps import factstore

    track = SyntheticTrack("V0335 Conflict Ring", "GP", 1_400.0, 5, corners=8, corner_radius_m=25.0)
    folder = write_session(tmp_path / "sessions", track, laps=1, hz=20.0)
    facts.of_folder(folder)
    want = facts.directory() / facts.drive_identity(folder)
    stamp, payload, key = _one_lap(factstore.container_path(want), 1)
    for tag in ("a", "b"):
        donor = facts.directory() / f"{folder.name}-{tag * 10}"
        donor.mkdir(parents=True)
        other = dict(payload)
        if tag == "b":
            other = {**payload, "declared_m": float(payload.get("declared_m") or 0.0) + 1.0}
        factstore.replace_many(factstore.container_path(donor),
                               [(factstore.FACTS, 1, stamp, other, key)])
    want.rename(facts.directory() / f"{folder.name}-{'c' * 10}")
    report = facts.merge_drive(folder)
    assert report["conflicts"], "two different records for one key were merged silently"
    assert report["recomputed"] == [1], report
    assert facts.read(facts.laps_of(folder)[1]) is not None


def test_the_cleanup_report_names_the_three_kinds_and_deletes_nothing_without_the_flag(
        tmp_path, capsys, own_store) -> None:
    """v0.3.35, the person's rule: *"The rig will back up `.cache` and run the delete only with the
    driver's OK."* So the default run prints the plan and touches nothing, and `--cleanup` is the only
    thing that deletes — the three kinds the plan names, and no fourth."""
    from laps import factstore

    track = SyntheticTrack("V0335 Clean Ring", "GP", 1_400.0, 5, corners=8, corner_radius_m=25.0)
    folder = write_session(tmp_path / "sessions", track, laps=1, hz=20.0)
    facts.of_folder(folder)
    want = facts.directory() / facts.drive_identity(folder)
    stamp, payload, key = _one_lap(factstore.container_path(want), 1)

    empty = facts.directory() / f"{folder.name}-{'1' * 10}"
    empty.mkdir(parents=True)
    test = facts.directory() / f"{store_identity.TEST_DRIVE_PREFIX}ring_f-hit-g1-{'2' * 10}"
    test.mkdir(parents=True)
    factstore.replace_many(factstore.container_path(test), [(factstore.FACTS, 1, stamp, payload, key)])
    donor = facts.directory() / f"{folder.name}-{'3' * 10}"
    donor.mkdir(parents=True)
    factstore.replace_many(factstore.container_path(donor), [(factstore.FACTS, 1, stamp, payload, key)])

    assert store_identity.main(["--pool", str(folder.parent)]) == 0
    report = capsys.readouterr().out
    assert "--cleanup would delete 3 folder(s)" in report, report
    assert "nothing has been deleted" in report
    for path in (empty, test, donor, want):
        assert path.is_dir(), f"{path.name} was deleted by a reporting run"

    assert store_identity.main(["--cleanup", "--pool", str(folder.parent)]) == 0
    assert not empty.exists(), "an empty folder was not taken"
    assert not test.exists(), "a synthetic test drive's store was not taken"
    assert not donor.exists(), "a donor whose every record is in the identity folder was not taken"
    assert want.is_dir() and facts.read(facts.laps_of(folder)[1]) is not None


def test_the_cleanup_leaves_a_donor_with_a_record_the_identity_folder_lacks(
        tmp_path, capsys, own_store) -> None:
    """**Never a folder whose records are not accounted for.** A donor holding a record the identity
    folder does not have (another measurement of the lap, or a lap the merge never carried) is left, and
    the report says how many records it is. A store whose drive is not in the pool is left too: a drive
    can be moved back."""
    from laps import factstore

    track = SyntheticTrack("V0335 Keep Ring", "GP", 1_400.0, 5, corners=8, corner_radius_m=25.0)
    folder = write_session(tmp_path / "sessions", track, laps=1, hz=20.0)
    facts.of_folder(folder)
    want = facts.directory() / facts.drive_identity(folder)
    stamp, payload, key = _one_lap(factstore.container_path(want), 1)

    other = facts.directory() / f"{folder.name}-{'4' * 10}"
    other.mkdir(parents=True)
    factstore.replace_many(factstore.container_path(other),
                           [(factstore.FACTS, 1, stamp, {**payload, "declared_m": 1.0}, key)])
    gone = facts.directory() / f"2026-02-02_0202_ams2_gone_f-hit-g1-{'5' * 10}"
    gone.mkdir(parents=True)
    factstore.replace_many(factstore.container_path(gone), [(factstore.FACTS, 1, stamp, payload, key)])
    before = (facts._inventory(other), facts._inventory(gone))

    assert store_identity.main(["--cleanup", "--pool", str(folder.parent)]) == 0
    report = capsys.readouterr().out
    assert "left (not accounted for): 2 folder(s)" in report, report
    assert other.is_dir() and gone.is_dir(), "a folder that was not accounted for was deleted"
    assert (facts._inventory(other), facts._inventory(gone)) == before
    assert want.is_dir()


def test_the_cleanup_refuses_a_pool_that_names_no_drive(tmp_path, capsys, own_store) -> None:
    """A mistyped `--pool` must not be a delete: nothing can be accounted for, so nothing is taken."""
    empty_pool = tmp_path / "nothing-here"
    empty_pool.mkdir()
    make = facts.directory() / f"2026-01-01_0000_ams2_ring_f-hit-g1-{'9' * 10}"
    make.mkdir(parents=True)
    (make / "facts.scb").write_bytes(b"x")
    assert store_identity.main(["--cleanup", "--pool", str(empty_pool)]) == 2
    assert "nothing to account records against" in capsys.readouterr().out
    assert make.is_dir(), "a pool with no drive still deleted a folder"


def test_a_record_with_a_span_no_measurement_could_make_is_counted_at_start_up_and_measured_in_the_sweep(
        tmp_path) -> None:
    """v0.3.35: `migrate` (v0.3.32–v0.3.34) re-lays a container's records without their span, and a
    wrong record that never moves keeps its hash — so the store itself has to be read to find one.

    The **start-up counts** them and nothing more: measuring one 25 km lap again costs **55–79 ms**
    (measured here), so a store with many of them is a minute of work the first page must not wait for.
    The **sweep** measures them (`core.warm`), and the count is printed either way. A second start finds
    nothing and writes not one byte.
    """
    from core import warm
    from laps import factstore

    track = SyntheticTrack("V0335 Span Ring", "GP", 1_400.0, 5, corners=8, corner_radius_m=25.0)
    folder = write_session(tmp_path / "sessions", track, laps=2, hz=20.0)
    facts.of_folder(folder)
    want = facts.directory() / facts.drive_identity(folder)
    container = factstore.container_path(want)
    stamp, payload, key = _one_lap(container, 1)
    assert payload["end_m"] > payload["start_m"]
    #: the record a `migrate` re-encode left: the same marks, and `0–0` where the span was
    factstore.replace_many(container, [(factstore.FACTS, 1, stamp,
                                       {**payload, "start_m": 0.0, "end_m": 0.0}, key)])
    assert facts.zero_span_laps(folder) == [1]

    summary = facts.adopt_all(folder.parent)
    assert summary["zero_span"] == 1, summary
    #: **not measured at start-up**: the record still carries what the re-encode wrote
    still = factstore.load_all_keys(container, kind=factstore.FACTS)[1][2]
    assert still["end_m"] == 0.0, "the start-up measured a lap, before the first page could be served"

    done = warm.warm_laps([folder], pause_s=0.0, ideals=False, reports=False, stores=False,
                          pool=False, pages=False)
    assert done["remeasured"] == 1 and done["dropped"] == 0, done
    repaired = factstore.load_all_keys(container, kind=factstore.FACTS)[1][2]
    assert repaired["end_m"] > repaired["start_m"], (repaired["start_m"], repaired["end_m"])
    assert facts.zero_span_laps(folder) == []
    assert facts.read(facts.laps_of(folder)[1]) is not None

    # a second sweep finds nothing to measure and rewrites nothing
    before = (container.stat().st_size, container.stat().st_mtime_ns,
              hashlib.sha256(container.read_bytes()).hexdigest())
    again = warm.warm_laps([folder], pause_s=0.0, ideals=False, reports=False, stores=False,
                           pool=False, pages=False)
    assert again["remeasured"] == 0 and again["dropped"] == 0, again
    assert (container.stat().st_size, container.stat().st_mtime_ns,
            hashlib.sha256(container.read_bytes()).hexdigest()) == before, "a sweep rewrote the store"


def test_a_record_whose_lap_cannot_be_measured_now_is_dropped_not_kept_wrong(tmp_path) -> None:
    """The other half: a `0–0` record whose lap can no longer be measured is a record with no answer
    behind it, so it is **dropped** (the next read that can measure the lap writes it again) rather than
    left in the store pretending a 0 m lap."""
    from laps import factstore

    track = SyntheticTrack("V0335 Drop Ring", "GP", 1_400.0, 5, corners=8, corner_radius_m=25.0)
    folder = write_session(tmp_path / "sessions", track, laps=2, hz=20.0)
    facts.of_folder(folder)
    container = factstore.container_path(facts.directory() / facts.drive_identity(folder))
    stamp, payload, key = _one_lap(container, 2)
    lap = facts.laps_of(folder)[2]
    #: the lap as a header with no rows: `measure` answers None for it
    header, _, _rest = lap.read_text(encoding="utf-8").partition("\n")
    lap.write_text(header + "\n", encoding="utf-8", newline="")
    factstore.replace_many(container, [(factstore.FACTS, 2, stamp,
                                       {**payload, "start_m": 0.0, "end_m": 0.0}, key)])
    report = facts.repair_spans(folder)
    assert report == {"laps": [], "dropped": [2]}, report
    assert 2 not in factstore.load_all_keys(container, kind=factstore.FACTS), (
        "a record no measurement made was left in the store")


def test_the_cleanup_takes_a_killed_writes_temporary_and_keeps_one_in_flight(
        tmp_path, capsys, own_store) -> None:
    """The rig's §8: `lap_001.json.21216-25596.tmp`. `write_json_atomic` names its temporary with the
    writer's own pid and thread, so a kill between the write and the `os.replace` leaves one — and a
    writer that is *still working* has one on disk at this moment, which is why only a file **older
    than an hour** may go (the slowest write this app makes is a 25 km lap's 1.4 s).
    """
    import os
    import time

    from laps import factstore

    track = SyntheticTrack("V0335 Tmp Ring", "GP", 1_400.0, 5, corners=8, corner_radius_m=25.0)
    folder = write_session(tmp_path / "sessions", track, laps=1, hz=20.0)
    facts.of_folder(folder)
    want = facts.directory() / facts.drive_identity(folder)
    stale = factstore.container_path(want).with_name("lap_001.json.21216-25596.tmp")
    stale.write_bytes(b"x")
    old = time.time() - 2 * 3600
    os.utime(stale, (old, old))
    fresh = factstore.container_path(want).with_name("lap_001.json.1-2.tmp")
    fresh.write_bytes(b"x")

    assert store_identity.main(["--cleanup", "--pool", str(folder.parent)]) == 0
    report = capsys.readouterr().out
    assert "stray temporary file(s) older than 1 h: 1" in report, report
    assert not stale.exists(), "a killed write's temporary was left in the store"
    assert fresh.exists(), "a temporary a writer may be filling right now was deleted"
    assert want.is_dir() and facts.read(facts.laps_of(folder)[1]) is not None
