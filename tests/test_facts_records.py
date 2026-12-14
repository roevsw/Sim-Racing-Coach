"""`tools/facts_records.py`: a container's records by key and **hash**, so a rewrite is not a loss.

The rig's v0.3.33 install shrank 49 of 50 containers by exact multiples of 251 bytes. A size says
something happened; a hash says whether an answer moved. These tests pin both halves: the tool names
every record, and a **re-stamped** record keeps its payload hash while the file shrinks by the stamp's
own difference (v0.3.32's provenance stamp was 256 bytes, v0.3.33's rule version is 5 — 251 apart).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "tools"))

import facts_records  # noqa: E402
from laps import factstore  # noqa: E402


def _payload(lap: int) -> dict:
    return {"start_m": 0.0, "end_m": 10.0, "declared_m": 10.0,
            "marks": [[float(lap), 0.0, 1.0, 2.0, 3.0]], "excursions": None,
            "line": "", "last": None}


def test_the_tool_names_every_record_of_every_kind(tmp_path: Path) -> None:
    container = tmp_path / "drive-abc123" / "facts.scb"
    container.parent.mkdir(parents=True)
    factstore.replace(container, factstore.FACTS, 1, "[1,1]", _payload(1))
    factstore.replace(container, factstore.SCAN, 1, "[1,1]", {"lap_time_s": 1.0})
    rows = facts_records.records(container)
    assert {(row["kind"], row["lap"]) for row in rows} == {("FACTS", 1), ("SCAN", 1)}, rows
    for row in rows:
        assert row["stamp_bytes"] == 5 and row["payload_bytes"] > 0, row
    assert facts_records.containers(tmp_path) == [container]


def test_a_restamp_keeps_the_payload_and_moves_only_the_size(tmp_path: Path) -> None:
    """The rig's 251 bytes: the same answer under a longer stamp is a bigger file, not a lost field."""
    container = tmp_path / "drive-abc123" / "facts.scb"
    container.parent.mkdir(parents=True)
    short = "[1,1]"
    #: v0.3.32's stamp was exactly 256 bytes on the rig's install (five rule files' names, sizes and
    #: mtimes); 256 − 5 = 251, which is the unit every one of the 49 shrinks was a multiple of.
    long_stamp = "x" * 256
    factstore.replace(container, factstore.FACTS, 1, short, _payload(1))
    small = container.stat().st_size
    before = facts_records.records(container)[0]
    factstore.replace(container, factstore.FACTS, 1, long_stamp, _payload(1))
    large = container.stat().st_size
    after = facts_records.records(container)[0]
    assert large - small == len(long_stamp) - len(short) == 251, (small, large)
    assert after["payload_sha"] == before["payload_sha"], "a re-stamp changed the answer"
    assert after["stamp_sha"] != before["stamp_sha"]


def test_the_json_is_what_a_before_and_after_diff_needs(tmp_path: Path, capsys) -> None:
    container = tmp_path / "drive-abc123" / "facts.scb"
    container.parent.mkdir(parents=True)
    factstore.replace(container, factstore.FACTS, 7, "[1,1]", _payload(7))
    assert facts_records.main([str(container), "--json", "--label", "before"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["label"] == "before"
    (row,) = payload["records"]
    assert row["lap"] == 7 and row["kind"] == "FACTS"
    assert set(row) >= {"container", "kind", "lap", "stamp_bytes", "stamp_sha",
                        "payload_bytes", "payload_sha"}


def test_the_records_key_by_drive_so_a_rename_shows_no_change(tmp_path: Path) -> None:
    """The driver's point (v0.3.35): v0.3.35 renames **every** store folder at the install.

    A comparison keyed on the container name would then report every record as dropped and added again.
    The rows carry `drive` — the container's name without its identity tag — so a before/after diff across
    the rename says 0 changed, which is what the rig will run.
    """
    import hashlib

    from ingest.synthetic import SyntheticTrack, write_session
    from laps import facts

    track = SyntheticTrack("V0335 Rename Ring", "GP", 1_400.0, 5, corners=8, corner_radius_m=25.0)
    folder = write_session(tmp_path / "sessions", track, laps=2, hz=20.0)
    facts.of_folder(folder)
    want = facts.directory() / facts.drive_identity(folder)
    old = facts.directory() / f"{folder.name}-{hashlib.sha1(str(folder).encode('utf-8')).hexdigest()[:10]}"
    want.rename(old)
    before = {row["drive"]: row for row in facts_records.records(factstore.container_path(old))}
    facts.adopt_identity(folder)
    after = {row["drive"]: row for row in
             facts_records.records(factstore.container_path(want))}
    assert before and set(before) == set(after), (sorted(before), sorted(after))
    assert {row["payload_sha"] for row in before.values()} == {row["payload_sha"] for row in after.values()}
    assert {row["container"] for row in before.values()} != {row["container"] for row in after.values()}


def test_the_tool_counts_a_record_whose_span_no_measurement_could_have_made(tmp_path: Path,
                                                                          capsys) -> None:
    """v0.3.35: the one field a hash cannot judge, and the reason the rig runs this twice.

    `pack_facts` read `span` while a record read back out of a container answers `start_m`/`end_m`, so
    every record **re-encoded** from a decoded one — `migrate`, in v0.3.32, v0.3.33 and v0.3.34, and
    v0.3.35's first merge — was written with a span of `0–0`. **A wrong record that never moves keeps its
    hash**, so the before/after diff this tool exists for cannot show it: `measure` never writes a
    non-positive span, so `end_m <= start_m` is a record no measurement made, and it is counted here.
    """
    container = tmp_path / "drive-abc123" / "facts.scb"
    container.parent.mkdir(parents=True)
    factstore.replace(container, factstore.FACTS, 1, "[1,1]", _payload(1))
    #: exactly what `pack_facts` wrote for a decoded record: the marks are right, the span is `0–0`
    factstore.replace(container, factstore.FACTS, 2, "[1,1]", {**_payload(2), "start_m": 0.0,
                                                              "end_m": 0.0})
    assert facts_records.main([str(tmp_path), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["records_without_a_measurable_span"] == 1
    spans = {row["lap"]: row["span_m"] for row in payload["records"] if row["kind"] == "FACTS"}
    assert spans[1] == [0.0, 10.0] and spans[2] == [0.0, 0.0], spans
    assert facts_records.main([str(tmp_path)]) == 0
    text = capsys.readouterr().out
    assert "records without a measurable span (a 0–0 span" in text
    assert "drive-abc123 lap 2: span 0.0–0.0 m" in text
    assert "drive-abc123 lap 1: span" not in text, "the record a measurement made was counted"


def test_the_tool_names_the_twin_a_drive_record_depends_on(tmp_path: Path, capsys) -> None:
    """v0.3.35: a drive's record is a **two-folder** answer, so the tool names the twin and the count.

    `laps.pb.record_answers` merges the native recording's validity and weather into a SimHub copy's
    laps, so a record built beside its twin must not be served to the same drive laid out alone. The
    tool is what the rig reads to see which twin a stored record used (`twin <folder name>`), how many
    native windows of the drive's car/track/layout were in the pool when it was made (`twins <in the
    key> / <now>`), and whether that is still this drive's answer (`current`, or `STALE`).
    """
    from laps import facts

    meta = {"game": "ams2", "track": "Ring", "layout": "GP", "car": "f-hit-g1",
            "date_utc": "2026-11-29T20:00:26Z", "source": "simhub", "laps": []}
    pool = tmp_path / "sessions"
    drive = pool / "2026-11-29_2001_simhub_ring_f-hit-g1"
    (drive / "laps").mkdir(parents=True)
    (drive / "laps" / "lap_001.csv").write_text("t_s\n1.0\n", encoding="utf-8")
    (drive / "session.json").write_text(json.dumps(meta), encoding="utf-8")
    store = tmp_path / "store" / f"{drive.name}-abc1234567"
    store.mkdir(parents=True)
    record = {"v": facts.DRIVE_VERSION, "code": facts.DRIVE_RULES, "folder": str(drive),
              "key": facts._normal_key(facts.drive_key(drive)),
              "twin": "2026-11-29_2000_native_ring_f-hit-g1", "report": {"session_id": drive.name}}
    (store / "_drive.json").write_text(json.dumps(record), encoding="utf-8")

    # LOCAL FIX L26 (rig 2026-12-10): the record follows the twin it names — current while the twin's
    # folder is there, STALE when it has gone. No count of native windows is in the key any more.
    native = pool / "2026-11-29_2000_native_ring_f-hit-g1"
    (native / "laps").mkdir(parents=True)
    (native / "laps" / "lap_001.csv").write_text("t_s\n1.0\n", encoding="utf-8")
    (native / "session.json").write_text(
        json.dumps({**meta, "source": "native_ams2", "date_utc": "2026-11-29T20:00:22Z"}),
        encoding="utf-8")

    (row,) = facts_records.drive_records(store)
    assert row["twin"] == "2026-11-29_2000_native_ring_f-hit-g1", row
    assert row["fresh"] is True, row
    assert facts_records.main([str(store)]) == 0
    text = capsys.readouterr().out
    assert "twin 2026-11-29_2000_native_ring_f-hit-g1" in text, text
    assert "current" in text, text

    #: the twin goes: the record is not this drive's any more, and it is never "wrong", so the tool
    #: says the sweep redoes it, not that the answer was false
    import shutil

    shutil.rmtree(native)
    (row,) = facts_records.drive_records(store)
    assert row["fresh"] is False, row
    assert facts_records.main([str(store)]) == 0
    assert "STALE" in capsys.readouterr().out
