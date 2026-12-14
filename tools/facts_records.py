"""Every record in a drive's `facts.scb`, by key and hash — so a before/after can be compared.

    python tools/facts_records.py <path> [--json] [--label NAME]

`<path>` is a container, a drive folder under `.cache/facts`, or a `.cache/facts` directory (searched
recursively). For each record it prints the container, its kind (`FACTS`, `SCAN`, `VERDICT`), the lap,
the **stamp's length and sha256**, and the **payload's length and sha256** — and for a facts record its
**span**, which is the one number a hash cannot judge (v0.3.35).

**Why the span.** `pack_facts` read `span` while a record read back out of a container answers
`start_m`/`end_m`, so every record **re-encoded** from a decoded one was written with a span of `0–0`.
`migrate` did that in v0.3.32, v0.3.33 and v0.3.34 (it re-lays the whole container whenever it moves a
legacy `lap_NNN.json`), and v0.3.35's first merge did it to every donor. **A wrong record that never
moves keeps its hash**, so the before/after diff this tool exists for cannot show it: the span has to be
read. `measure` never writes a span that is not positive, so a facts record whose `end_m` is not greater
than its `start_m` is a record no measurement made — and the v0.3.35 install measures it again. Run this
before and after the install and compare the last line.

**Why hashes and not sizes.** v0.3.33's install shrank 49 of 50 containers, and the arithmetic named the
cause without naming a lost field: every shrink was an exact multiple of **251 bytes**, and 251 is exactly
the difference between v0.3.32's provenance stamp (256 bytes: the five rule files' names, sizes and
mtimes) and v0.3.33's rule version (5 bytes, `[1,1]`). So *k* × 251 is *k* records **re-stamped**, and the
answers themselves are untouched — their payload bytes are the same. A size can only tell you that
something happened; the payload hash tells you whether anything was lost. Compare two runs:

    python tools/facts_records.py D:/sim-coach/.cache/facts --json > before.json
    ... install, warm up, restart ...
    python tools/facts_records.py D:/sim-coach/.cache/facts --json > after.json

and diff them: a payload whose hash changed was **recomputed**; one whose hash is the same and whose stamp
changed was only **re-stamped**; a key present before and absent after was **dropped**.

**And the drive record's twin** (v0.3.35, the person's ruling). A drive's page record (`_drive.json` beside
the container) is a *two-folder* answer: a SimHub copy's validity and weather are the native recording's
(`laps.pb.record_answers`), so the record says something about a folder beside the drive. It now names the
twin it used (`twin <folder name>`, or `none`) and its key carries the number of native windows of the
drive's car/track/layout in the pool (`twins <in the key> / <now>`), so a record built beside its twin is
not served to the same drive laid out **alone** and back. The last section of the output prints one line per
drive record with those two facts and whether the key is still this drive's `now` (`current`, or `STALE`
and the sweep redoes it — a page still answers with it, marked as being updated).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from laps import factstore  # noqa: E402  (the reader is the subject, not a helper)

KINDS = ((factstore.FACTS, "FACTS"), (factstore.SCAN, "SCAN"), (3, "VERDICT"))


def containers(path: Path) -> list[Path]:
    """Every container under a path: one file, a drive folder, or a whole `.cache/facts` tree."""
    if path.is_file():
        return [path]
    return sorted(path.glob(f"**/*{factstore.SUFFIX}"))


#: A store folder is `<drive name>-<10 hex>`. The **drive name** is what survives a rename — v0.3.35 moved
#: every store from a hash of its path to a hash of the drive's identity — so a before/after comparison
#: must key on it and not on the container, which changes at that install.
_TAG = re.compile(r"-[0-9a-f]{10}$")


def _drive_of(container: Path) -> str:
    """The drive a store folder belongs to: the container's name without its identity tag."""
    return _TAG.sub("", container.parent.name)


def records(container: Path) -> list[dict]:
    """One entry per record: kind, lap, stamp length and sha, payload length and sha."""
    out: list[dict] = []
    for kind, label in KINDS:
        try:
            found = factstore.load_all(container, kind=kind)
        except (TypeError, ValueError):          # a kind this build does not know is not an error
            found = {}
        for lap, (stamp, payload) in sorted(found.items()):
            body = json.dumps(payload, sort_keys=True, default=str).encode("utf-8")
            entry = {"drive": _drive_of(container), "container": container.parent.name,
                     "kind": label, "lap": int(lap),
                     "stamp_bytes": len(str(stamp).encode("utf-8")),
                     "stamp_sha": hashlib.sha256(str(stamp).encode("utf-8")).hexdigest()[:16],
                     "payload_bytes": len(body),
                     "payload_sha": hashlib.sha256(body).hexdigest()[:16]}
            if kind == factstore.FACTS:
                #: the one field a hash cannot judge: `measure` writes only a positive span, so
                #: `not end_m > start_m` is a record **no measurement made** (a re-encoded one)
                entry["span_m"] = [payload.get("start_m"), payload.get("end_m")]
            out.append(entry)
    return out


def _drive_files(path: Path) -> list[Path]:
    """Every drive record (`_drive.json`) under a path: one store folder's, or a whole tree's."""
    from laps import facts

    if path.is_file():
        beside = path.parent / facts.DRIVE_FILE
        return [beside] if beside.is_file() else []
    return sorted(path.glob(f"**/{facts.DRIVE_FILE}"))


def drive_records(path: Path) -> list[dict]:
    """Every **drive record** under a path: the drive it answers for, and the twin it used (v0.3.35).

    A drive's page record is a two-folder answer — a SimHub copy's validity and weather are the native
    recording's (`laps.pb.record_answers`) — so since v0.3.35 the record names the twin it used
    (`"twin"`, the native folder's name, or `None`) and its key carries the number of native windows
    of the drive's car/track/layout in the pool (`key.twins`). `fresh` is the same question
    `laps.facts.drive_state` asks — this build's rule version **and** this drive's key now, the twin
    count included — asked against the drive folder the record names, so `STALE` here is a record the
    sweep will redo (and which a page still answers with, marked as being updated).
    """
    from laps import facts

    out: list[dict] = []
    for record in _drive_files(path):
        entry: dict[str, object] = {"store": record.parent.name, "drive": None, "folder": None,
                                    "twin": None, "twins": None, "twins_now": None, "fresh": None,
                                    "note": ""}
        try:
            payload = json.loads(record.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            entry["note"] = "the record cannot be read"
            out.append(entry)
            continue
        if not isinstance(payload, dict):
            entry["note"] = "the record is not a JSON object"
            out.append(entry)
            continue
        folder = Path(str(payload.get("folder") or ""))
        stored = payload.get("key") if isinstance(payload.get("key"), dict) else {}
        entry.update({"drive": folder.name or None, "folder": str(folder) if str(folder) else None,
                      "twin": payload.get("twin"),
                      "twins": payload.get("natives", stored.get("twins"))})
        # LOCAL FIX L26: the key carries no twin count any more; a stored one is ignored
        if str(folder) and folder.is_dir():
            entry["twins_now"] = facts.drive_twins(folder)
            entry["fresh"] = facts.record_fresh(payload, folder)          # the app's own rule
        else:
            entry["note"] = (entry["note"] or "") + "the drive folder is not on this machine"
        out.append(entry)
    return out


def _measurable(entry: dict) -> bool:
    """Did `laps.facts.measure` write this span? It writes only a positive one (`end_m > start_m`)."""
    span = entry.get("span_m")
    if not span:
        return False
    try:
        start, end = float(span[0] or 0.0), float(span[1] or 0.0)
    except (TypeError, ValueError):
        return False
    return end > start


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Every record in a facts.scb, by key and hash.")
    parser.add_argument("path", type=Path, help="a container, a drive folder, or a .cache/facts tree")
    parser.add_argument("--json", action="store_true", help="one JSON object, for a before/after diff")
    parser.add_argument("--label", default="", help="a name for this run, carried in the JSON")
    args = parser.parse_args(argv)
    path = args.path
    if not path.exists():
        print(f"{path}: no such file or directory", file=sys.stderr)
        return 2
    rows: list[dict] = []
    for container in containers(path):
        rows.extend(records(container))
    impossible = [row for row in rows if row["kind"] == "FACTS" and not _measurable(row)]
    drives = drive_records(path)
    if args.json:
        print(json.dumps({"label": args.label or str(path), "records": rows,
                          "drive_records": drives,
                          "records_without_a_measurable_span": len(impossible)},
                         indent=1, sort_keys=True))
        return 0
    by_container: dict[str, list[dict]] = {}
    for row in rows:
        by_container.setdefault(row["container"], []).append(row)
    for name, entries in sorted(by_container.items()):
        kinds = " ".join(sorted({entry["kind"] for entry in entries}))
        print(f"{name}  {len(entries)} record(s)  {kinds}")
        for entry in entries:
            span = ""
            if entry["kind"] == "FACTS" and entry.get("span_m") is not None:
                start, end = entry["span_m"]
                span = f"  span {start}–{end} m" + ("" if _measurable(entry) else "  ← no measurement")
            print(f"   {entry['kind']:<8} lap {entry['lap']:>3}  "
                  f"stamp {entry['stamp_bytes']:>4} B {entry['stamp_sha']}  "
                  f"payload {entry['payload_bytes']:>8} B {entry['payload_sha']}{span}")
    if not rows:
        print(f"{path}: no record in any container")
    #: **the line the rig compares** (v0.3.35): 0 before the install means nothing to measure again;
    #: more than 0 means a `migrate` re-encoded a record without its span, and the install fixes it
    print(f"records without a measurable span (a 0–0 span, or any span a lap cannot have): "
          f"{len(impossible)}")
    for row in impossible[:20]:
        start, end = row["span_m"]
        print(f"   {row['drive']} lap {row['lap']}: span {start}–{end} m")
    if len(impossible) > 20:
        print(f"   … and {len(impossible) - 20} more")
    #: v0.3.35: **the twin a drive record depends on**, and whether its key is still this drive's in
    #: this pool. A copy's record holds its native twin's validity and weather, so the twin's name and
    #: the pool's count of native windows are part of what "this record is current" means.
    if drives:
        print(f"drive records ({len(drives)}), and the twin each one used:")
        for entry in drives:
            twin = entry["twin"] if entry["twin"] is not None else "none"
            twins = entry["twins"] if entry["twins"] is not None else "—"
            now = entry["twins_now"] if entry["twins_now"] is not None else "—"
            if entry["fresh"] is True:
                mark = "current"
            elif entry["fresh"] is False:
                mark = "STALE — the sweep redoes it, a page still answers with it"
            else:
                mark = "not checkable here"
            print(f"   {entry['store']}  drive {entry['drive'] or '—'}  twin {twin}  "
                  f"twins {twins} in the key / {now} now  {mark}"
                  + (f"  ({entry['note']})" if entry["note"] else ""))
    elif containers(path):
        print("drive records (0): no drive has a `_drive.json` beside its facts yet")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
