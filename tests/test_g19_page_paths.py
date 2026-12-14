"""G19 — the path check the driver's own pages failed, and the one wording the 1604 note changes.

v0.3.9 rig check §2 B. Three `test_g8_leftover` tests failed on the rig and none of them was a page
fault: "no path on the page" took `km/h`, `x/z` and `y/z` out of the text and then counted **every**
`/` that was left. On the driver's pages the slashes that were left are prose —

* `7 deg/s less yaw`, the sentence `analysis/mistakes.py` writes for an understeering corner
  (1604 corner notes),
* `invalid – warm-up / out-lap`, the label `laps/classify.py` gives the lap after a restart
  (History),

— and the word `session.json` in the damaged-stream note was counted as a file name too. It was
checked by hand on the rig: no drive letter, backslash, path or `EmptyLap` on any page of the 17
drives. So the check now looks for what a path *is* (`tests/page_paths.py`), and this file is the
table the release asked for: the strings a page may carry, and the strings it may not.

What this file pins:

1. the two prose strings the rig found, and the app's own wording for them, pass the check;
2. a real path still fails — `D:\\sim-coach\\sessions\\x`, `laps/lap_001.csv`, `EmptyLap: …`,
   `/opt/…`, `sessions/…`, `lap_011.csv`, `session.json` — each with the kind of path it is;
3. the two pages that carried the prose (History with a warm-up out-lap, a Report with the
   understeer sentence) show no path, and the prose is **on** them, so the test cannot pass by the
   page having quietly dropped the words;
4. the damaged-stream note says "the recorded lap list", every other word of it is unchanged, and no
   page names `session.json` any more.

Nothing here changes a lap time, a best lap, a reference, a delta or a pixel: one check and one
phrase. Not verified on Windows: the pages are the same bytes there, and the check is a regex over
text, but no Windows run was made for this file.
"""

from __future__ import annotations

import gzip
import inspect
import json
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
REPO = HERE.parent

from page_paths import assert_no_paths, path_evidence, path_kind, visible_text   # noqa: E402
from real_drives import drive, needs, require                                    # noqa: E402

#: the 11:34 drive: its lap 2 is the warm-up out-lap of the restart, so History prints the label
CRASH = drive("2026-11-29_1134_ams2_nurburgring-2020_formula-hitech-gen1-model3")
needs_crash = needs(CRASH, "the 11:34 drive (the warm-up out-lap is on it)")

#: the sentence `analysis/mistakes.py` writes for an understeering corner, unit and all
UNDERSTEER = "0.12 more steering lock than the reference for 7 deg/s less yaw: the front washed out"

#: the label `laps/classify.py` gives the lap after a restart — a slash, and not a path
WARM_UP = "invalid – warm-up / out-lap"


# ------------------------------------------------------------- 1. what a page is allowed to say
PROSE = (
    WARM_UP,
    "you understeered at Brünnchen 2 on 3 of 8 laps: " + UNDERSTEER,
    "the car kept rolling at 205 km/h (20 km/h down by then)",
    "no x/z positions on this session, so the map is a straight strip",
    "the file holds no usable rows, so nothing is compared for it",
    "gained 0.47 s or more; level, within 0.02 s",
    "you braked at 21% there while the reference trail-brakes at 0%",
    "lost 5 km/h (225 -> 220 km/h) in a 0.04 s step that peaked at 3.9 g over 0.05 s",
)


@pytest.mark.parametrize("text", PROSE)
def test_a_page_may_say_this(text: str) -> None:
    """A unit, a bare `/` between two words, and the sentences the pages are made of are not paths."""
    assert path_kind("deg/s") is None
    assert path_evidence(text) == {}, text
    assert_no_paths(text, "a sentence the driver's pages carry")


def test_the_two_strings_the_rig_found_are_the_apps_own_words() -> None:
    """So the table above cannot drift away from the sentence and the label the app really writes."""
    from analysis import mistakes
    from laps import classify

    assert "more steering lock than the reference for {abs(less):.0f} deg/s " in \
        inspect.getsource(mistakes)
    assert f'"{WARM_UP}"' in inspect.getsource(classify)


# ------------------------------------------------------------- 2. and what it may never say
PATHS = (
    (r"D:\sim-coach\sessions\x", "drive letter"),
    ("D:/sim-coach/sessions/x", "drive letter"),
    (r"laps\lap_001.csv", "backslash"),
    ("laps/lap_001.csv", "file name"),
    ("/opt/mathlib/Mathlib/Data.lean", "absolute path"),
    ("sessions/2026-11-29_1604_ams2_nurburgring-2020_formula-hitech-gen1-model3",
     "folder of the app"),
    ("api/session/2026-11-29_1604", "two slashes"),
    ("lap_011.csv", "file name"),
    ("raw.csv.gz", "file name"),
    ("session.json", "file name"),
    (r"EmptyLap: D:\sim-coach\sessions\2026-11-29_1604_…\laps\lap_011.csv: fewer than 3 usable rows",
     "exception"),
)


@pytest.mark.parametrize("text, kind", PATHS)
def test_a_real_path_is_still_caught(text: str, kind: str) -> None:
    """The check keeps its teeth: the defect it exists for (`EmptyLap:` with a full path) still fails."""
    found = path_evidence(text)
    assert any(found.values()), f"a path on a page went unnoticed: {text!r}"
    assert found[kind], (text, kind, found)
    with pytest.raises(AssertionError):
        assert_no_paths(text, "a page with a path on it")


def test_the_punctuation_a_sentence_adds_does_not_hide_a_path() -> None:
    """`(lap_011.csv)`, `"deg/s."`: the brackets and the full stop are the sentence's, not the path's."""
    with pytest.raises(AssertionError):
        assert_no_paths("see (lap_011.csv) for the rows.", "a sentence with a file name in brackets")
    assert_no_paths("it lost 7 deg/s.", "a sentence that ends in a unit")


# --------------------------------------- 3. the two pages that carried the prose, as the rig saw them
@needs_crash
def test_the_history_page_that_carried_a_warm_up_out_lap_shows_no_path(monkeypatch) -> None:
    """The rig's History: `invalid – warm-up / out-lap` was the slash the old check failed on."""
    from fastapi.testclient import TestClient

    from core import serve

    folder = require(CRASH, "the 11:34 drive")
    monkeypatch.setattr(serve, "SESSIONS_DIR", folder.parent)
    monkeypatch.setattr(serve, "_service", None)
    serve._REPORT_CACHE.clear()
    page = TestClient(serve.app).get("/history")

    assert page.status_code == 200
    text = visible_text(page.text)
    assert WARM_UP in text, text[:400]        # the label is on the page, so this is the rig's case
    assert_no_paths(text, "History")


@needs_crash
def test_a_report_carrying_the_understeer_sentence_shows_no_path() -> None:
    """The rig's 1604 Report: `7 deg/s less yaw` was the other slash, and `deg/s` is a unit."""
    from analysis.report import build_report
    from core.serve import _report_body

    report = build_report(require(CRASH, "the 11:34 drive"))
    report["notes"].append(f"repeated: you understeered at Brünnchen 2 on 3 of 8 laps: {UNDERSTEER}")
    text = visible_text(_report_body(report, None))

    assert "7 deg/s less yaw" in text, text[:400]
    assert_no_paths(text, "a Report with the understeer sentence on it")


# ------------------------------------------- 4. the one wording: the recorded lap list, not a file
def _rows(count: int) -> list[dict]:
    return [{"t_s": 0.02 * i, "lap": 1, "lap_dist_m": 100.0 * i, "speed_kmh": 80.0,
             "terrain_fl": 0} for i in range(count)]


def _member(rows: list[dict], *, header: bool = False) -> bytes:
    """One CSV chunk as bytes, the way `GzipTextWriter` writes it (no header unless asked)."""
    columns = ["t_s", "lap", "lap_dist_m", "speed_kmh", "terrain_fl"]
    body = "".join(",".join(f"{r[c]:.6f}" if c != "lap" else f"{r[c]:d}" for c in columns) + "\n"
                   for r in rows)
    head = ",".join(columns) + "\n" if header else ""
    return gzip.compress((head + body).encode(), mtime=0)


def _lap(number: int, time_s: float) -> dict:
    return {"number": number, "time_s": time_s, "type": "timed", "valid": True,
            "sector_times_s": [], "conditions": {}}


def _damaged_session(tmp_path: Path) -> Path:
    """A drive whose stream stops early — the shape the 1604 folder has on the rig (`test_damaged_stream`)."""
    folder = tmp_path / "2026-11-29_1604_ams2_nurburgring-2020_formula-hitech-gen1-model3"
    (folder / "laps").mkdir(parents=True)
    (folder / "raw.csv.gz").write_bytes(
        _member(_rows(30), header=True) + b"not gzip, and never was" * 40)
    (folder / "session.json").write_text(json.dumps({
        "format_version": 1, "game": "AMS2", "source": "simhub", "track": "Nurburgring_2020",
        "layout": "Nordschleife_2025_24hr", "car": "Formula HiTech Gen1 Model3",
        "car_class": "F-Hitech_Gen1", "date_utc": "2026-11-29T16:04:01Z",
        "track_length_m": 25389.5, "sample_hz": 50.92,
        "laps": [_lap(1, 452.86), _lap(2, 457.68)], "warnings": [],
    }), encoding="utf-8")
    return folder


def test_the_damaged_stream_note_says_the_recorded_lap_list(tmp_path: Path) -> None:
    """`The laps below come from the recorded lap list, not from the stream.` — every other word as it was."""
    from analysis.report import build_report
    from core.serve import _report_body

    report = build_report(_damaged_session(tmp_path))

    assert report["stream"]["damaged"] is True
    note = next(note for note in report["notes"] if "not from the stream" in note)
    assert note.endswith(
        ". The laps below come from the recorded lap list, not from the stream."), note
    body = _report_body(report, None)
    assert "The 2 lap(s) here come from the recorded lap list.</p>" in body, body[:600]
    text = visible_text(body)
    assert "session.json" not in text
    assert "lap files" not in text
    assert_no_paths(text, "a Report whose stream is damaged")


def test_no_page_sentence_names_the_session_file_any_more() -> None:
    """The rig's catch, in the shipped source: the page sentence that said `session.json` is gone."""
    for name in ("analysis/report.py", "core/serve.py"):
        source = (REPO / name).read_text(encoding="utf-8")
        assert "session.json and the lap files" not in source, name
