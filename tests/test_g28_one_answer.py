"""G28 — one answer per lap, on every tab: a valid ★ lap can never read "crashed".

THE DRIVER'S REPORT (2026-12-01, their Sebring drive, both sources). On **Graphs** the lap tick boxes
read `3 crashed / 4 crashed / 5 crashed / 8 ★ crashed / 9 crashed` (SimHub copy) and `3 crashed`
(native copy), while the Report of the same sessions listed those laps as **timed and valid** — so
the ★ best lap wore "crashed" on one tab and "valid" on another. The driver's words: *"one answer
per lap on every tab, as G16 asked. A valid ★ lap must never read 'crashed'."*

Where the word came from. `analysis/crash.py` **infers** that the car hit something, and
`analysis.report.apply_crash_labels` wrote that inference into the lap's `reason` key — the key that
means "the game threw this lap away" — on a lap the game had accepted. `core.serve_tabs.lap_checkboxes`
then printed `entry["reason"]` beside the lap as if it were the lap's status, and `_lap_strip` and the
Session tab's table did the same. Three pages, one word, and it was the validity answer's word.

The rule this release writes down:

1. a lap's state is **one** sentence, from **one** place — `laps.classify.state_sentence`, carried by
   `laps.authority.lap_state` — and every page prints that sentence or nothing;
2. an impact the analysis believes it found on a lap the game accepted is an **explanation**, never an
   invalidity: it reads `hit something, lap still valid`, it is never put in a validity cell, and the
   validity cell still says `valid`;
3. crash and mistake laps are still shown and still explained (the driver's hard rule) — the crash's
   own place stays in `reason_detail`, in `reason_label` for the laps that *are* invalid, and in the
   Report's "what happened" column.

What is pinned below:

* the rule itself, without a recording: `state_sentence`, `stated_lap`, `apply_crash_labels`,
  `lap_state` — including the case that started the release (a valid lap's `reason` may never reach a
  page);
* **every lap of a real drive** — native and SimHub: the Graphs and Lines tick boxes name the same
  laps as the Report's table, with the same validity and the same ★, and no chip calls a lap the
  Report calls valid "crashed";
* the same answer in the Graphs/Lines legend and on the Session tab (its strip and its lap table);
* the driver's own sentence, `8 ★ crashed`, on the three drives in the development checkout where the ★ best lap
  itself hit something and the game accepted it — the base commit reads `10 ★ crashed` (the 1604
  folder), `2 ★ crashed` (the 1437 drive) and `6 ★ crashed` (the 1901 drive) — plus the measured case
  the report is about: the Imola SimHub drive's lap 4 is `timed, valid` in the Report and used to
  read `crashed` on Graphs, in the legend and in the Session table.

The rig check of v0.3.14 (2026-12-01) found the last of those failing on the rig's own copy of the
Imola SimHub drive with `KeyError: 2`: the driver deleted that drive's laps 1 and 2 (FIX-LIST G9,
`deleted_laps [1, 2]`), and the test looped `for number in (2, 6, 7)` over laps it had counted in
**one** checkout. A lap named by number is a lap the driver can delete, so the rule here is the one
`tests/real_drives.py` states: **the one lap the defect is about stays pinned by number** (lap 4),
and every other lap a real test looks at is read from the Report the drive itself builds — the
invalid laps, the laps the analysis believes hit something, the ★. A pinned lap that is gone skips
with a sentence naming the drive's own numbers and its `deleted_laps`, never a `KeyError`.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from real_drives import drive, facts

from analysis.report import apply_crash_labels, build_report
from laps.classify import REASONS, VALIDITY_NOT_KNOWN

HERE = Path(__file__).resolve().parent
REPO = HERE.parent

IMOLA_NATIVE = drive("2026-11-30_0014_ams2_imolaams2_formula-hitech-gen1-model3-3")
IMOLA_SIMHUB = drive("2026-11-30_0014_ams2_imolaams2_formula-hitech-gen1-model3-2")
MONZA = drive("2026-11-29_2140_ams2_monza_formula-hitech-gen1-model3-low-d")
#: the drives whose **★ best lap itself** hit something and was accepted by the game — the driver's
#: own sentence, `8 ★ crashed`, and on these three the base commit prints `10 ★ crashed`,
#: `2 ★ crashed` and `6 ★ crashed`
OLD = drive("2026-11-29_1604_ams2_nurburgring-2020_formula-hitech-gen1-model3")
NEW_1437 = drive("2026-11-29_1437_automobi_nurburgring-2020_formula-hitech-gen1-model3")
NEW_1901 = drive("2026-11-29_1901_ams2_nurburgring-2020_formula-hitech-gen1-model3")

#: a native copy, a SimHub copy, the rig's 28-lap native drive and the three drives whose ★ was hit
REAL_FOLDERS = [IMOLA_NATIVE, IMOLA_SIMHUB, MONZA, OLD, NEW_1437, NEW_1901]

reason_missing = "the recording is in neither sessions/ nor .scratch/"

#: the one sentence a valid lap that hit something wears (G28). It is read from the module under
#: test rather than repeated here, so the sentence is pinned in exactly one place — and the checks
#: below still fail if the rule stops being applied, because they compare pages with each other.
IMPACT_TEXT = "hit something, lap still valid"

#: The sentence a lap the game threw away wears when the crash is only the analysis's inference —
#: the words the rig's pages printed before the release, and the ones that may not move (G28's other
#: half: an invalid lap says exactly what it said before).
CRASHED_SENTENCE = "invalid – crashed (inferred)"

#: What a page may never say beside a lap the Report calls **valid**: the invalidity's own word and the
#: crash word. A reason key on its own (`pit_exit`, `crashed`) is the shape the base commit printed and
#: is refused too — but `out-lap (pit exit)` is not that shape: there the pit word qualifies the kind
#: the driver asked to keep (G27's vocabulary), so it is checked as a bare key, not as a substring.
FORBIDDEN_ON_A_VALID_LAP = ("invalid", "crashed")
BARE_REASON_KEYS = frozenset(
    {key for reason in REASONS if reason for key in (reason, reason.replace("_", " "))})


def _reads_as_a_verdict(text: str) -> bool:
    """Is this page text a verdict about a valid lap rather than a description of it?"""
    said = str(text or "").strip().lower()
    return (any(word in said for word in FORBIDDEN_ON_A_VALID_LAP)
            or said in BARE_REASON_KEYS)


# ---------------------------------------------------------------------------------------- reading
def _cells(row_html: str) -> list[tuple[str, bool]]:
    """`(visible text, carries the ★)` for each `<td>` of one rendered row."""
    out = []
    for cell in re.findall(r"<td[^>]*>(.*?)</td>", row_html, re.S):
        star = "★" in cell
        text = re.sub(r"<[^>]+>", "", cell).replace("★", "")
        out.append((re.sub(r"\s+", " ", text).strip(), star))
    return out


def _table_rows(html: str) -> dict[int, dict]:
    """The `<h3>Laps</h3>` table of a served page, lap by lap: type, validity, why, ★."""
    rows: dict[int, dict] = {}
    start = html.find("<h3>Laps</h3><table>")
    if start < 0:
        return rows
    block = html[start:].split("</table>", 1)[0]
    for match in re.finditer(r"<tr[^>]*>(.*?)</tr>", block, re.S):
        cells = _cells(match.group(1))
        if len(cells) < 6 or not re.match(r"^\d+$", cells[0][0]):
            continue
        # the Report's table gained "vs all-time best" (G33); the Session tab's did not, so the
        # two widths are read by their own layout
        validity, why = (5, 6) if len(cells) >= 7 else (4, 5)
        rows[int(cells[0][0])] = {"type": cells[1][0], "validity": cells[validity][0],
                                  "why": cells[why][0], "star": cells[0][1]}
    return rows


def _chips(page: str) -> dict[int, dict]:
    """One tick box per lap, as the page ships it: the lap, the ★, and the sentence beside it."""
    chips: dict[int, dict] = {}
    for chip in re.findall(r"<label class='lapbox[^']*'>(.*?)</label>", page, re.S):
        match = re.search(r"name='laps' value='(\d+)'", chip)
        if match is None:
            continue
        said = " ".join(re.findall(r"<span class='muted'>(.*?)</span>", chip, re.S))
        chips[int(match.group(1))] = {
            "star": "★" in chip,
            "said": re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", said)).strip(),
        }
    return chips


def _legend(page: str) -> dict[int, str]:
    """The colour legend under the tick boxes: lap → its whole visible text (`lap 3 ★ 118.869 s`)."""
    items: dict[int, str] = {}
    for chunk in page.split("<span class='legenditem'")[1:]:
        match = re.match(r" data-lap='(\d+)'", chunk)
        if match is None:
            continue
        body = chunk.split(">", 1)[1].split("</span></span>", 1)[0]
        items[int(match.group(1))] = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", body)).strip()
    return items


def _strip(page: str) -> dict[int, dict]:
    """The Session tab's lap strip: lap → the ★ and the sentence printed beside the bar."""
    rows: dict[int, dict] = {}
    for match in re.finditer(r"<a class='laprow[^']*'.*?</a>", page, re.S):
        row = match.group(0)
        number = re.search(r"<span class='lapno'>(\d+)", row)
        if number is None:
            continue
        why = re.search(r"<span class='lapwhy muted'>(.*?)</span>", row, re.S)
        rows[int(number.group(1))] = {
            "star": "★" in row.split("</span>")[0],
            "why": re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", why.group(1))).strip() if why else "",
        }
    return rows


def _client(folder: Path, monkeypatch):
    from fastapi.testclient import TestClient

    from core import serve

    monkeypatch.setattr(serve, "SESSIONS_DIR", folder.parent)
    monkeypatch.setattr(serve, "_service", None)
    serve._REPORT_CACHE.clear()
    return TestClient(serve.app)


def _report_page(folder: Path) -> str:
    from core import serve

    return serve._report_body(build_report(folder), None)


# --------------------------------------------------------------- the laps the drive actually has
#: The one lap this file pins by number: Imola SimHub lap 4 is what the driver's report is about
#: (Report `timed, valid`, three pages `crashed`). It is the defect, not a number one checkout
#: happened to count — and it exists on both copies of that drive (the driver deleted laps 1 and 2).
MEASURED_LAP = 4


def _by_number(report: dict) -> dict[int, dict]:
    """The Report's own rows, by lap number — the laps this copy of the drive actually has."""
    return {int(lap["number"]): lap for lap in report["laps"]}


def _require_laps(folder: Path, rows: dict[int, dict], numbers: tuple[int, ...]) -> None:
    """Skip, naming the drive's own numbers, when a copy of the drive no longer has a pinned lap.

    The driver deletes laps (G9), so a lap a test names by number can be gone on their machine — and a
    test may not fail because of that (`tests/real_drives.py`, the rig check of v0.3.9). Everything a
    test does not need by number is read from the Report instead, so this is only reached for the
    laps that *are* the defect.
    """
    absent = [number for number in numbers if number not in rows]
    if absent:
        pytest.skip(f"{folder.name}: the drive has no lap "
                    f"{', '.join(str(number) for number in absent)} — its laps are "
                    f"{sorted(rows)}, deleted laps {facts(folder)['deleted'] or 'none'}")


# ------------------------------------------------------------------- the rule, without a recording
def test_a_valid_lap_is_explained_and_never_called_invalid() -> None:
    """The sentence rule itself: the invalidity wins, then the kind, then the impact."""
    from laps.classify import (IMPACT_TEXT as sentence, detail_of, lap_kind, state_sentence,
                               IN_LAP_WHY, OUT_LAP_WHY)

    assert sentence == IMPACT_TEXT, "the one sentence moved — it is used on every page"
    assert state_sentence("valid", True) is None, "a normal valid lap has nothing to say"
    assert state_sentence("valid", True, True) == IMPACT_TEXT
    assert state_sentence("invalid – pit entry", False) == "invalid – pit entry"
    # a lap that is invalid says *why it is invalid*: the impact and the kind never replace that
    assert state_sentence("invalid – crashed (inferred)", False, True) == (
        "invalid – crashed (inferred)")
    assert state_sentence("invalid – pit entry", False, True, "in-lap") == "invalid – pit entry"
    # ...and a lap the game accepted keeps its kind, with the impact *beside* it (the review's ruling:
    # compose, do not replace — the driver's pit-lane vocabulary may not disappear from a page)
    assert state_sentence("valid", True, True, "in-lap") == f"in-lap; {IMPACT_TEXT}"
    assert state_sentence("valid", True, False, "out-lap (pit exit)") == "out-lap (pit exit)"
    assert state_sentence("valid", True, True, "out-lap (pit exit)") == (
        f"out-lap (pit exit); {IMPACT_TEXT}")
    assert state_sentence("valid", True, False, "in-lap", "20.266 s cannot be a lap") == (
        "in-lap; 20.266 s cannot be a lap")
    # a detail with no kind to attach it to is not printed beside the number of a flying lap
    assert state_sentence("valid", True, False, None, "20.266 s cannot be a lap") is None
    # the kind and the detail come from the authority's own fields
    assert lap_kind("in") == "in-lap" and lap_kind("out") == "out-lap"
    assert lap_kind("out", "pit_exit") == "out-lap (pit exit)"
    assert lap_kind("timed") is None
    assert detail_of(OUT_LAP_WHY) is None, "the kind is not said twice"
    assert detail_of(IN_LAP_WHY) is None
    assert detail_of(f"the floor; {IN_LAP_WHY}") == "the floor"


def test_the_authority_carries_the_sentence_for_every_lap() -> None:
    """`stated_lap` answers the state too: nothing for a flying lap, the kind for an in- or out-lap."""
    from laps.classify import IMPACT_TEXT as sentence, stated_lap

    flying = stated_lap({"number": 3, "time_s": 118.868, "type": "timed", "valid": True},
                        track_length_m=4_300.0)
    assert flying.valid and flying.state_text is None
    assert flying.to_dict()["state_text"] is None
    assert flying.to_dict()["impact"] is False
    invalid = stated_lap({"number": 4, "time_s": 121.013, "type": "timed", "valid": False,
                          "reason": "pit_entry"}, track_length_m=4_300.0)
    assert invalid.state_text == invalid.validity_text == "invalid – pit entry"
    # a valid out-lap says which kind of lap it is, and the pit word when the authority has one
    out_lap = stated_lap({"number": 1, "time_s": 79.402, "type": "out", "valid": True,
                          "reason": "pit_exit"}, track_length_m=25_389.5)
    assert out_lap.valid is True
    assert out_lap.state_text.startswith("out-lap (pit exit); 79.402 s cannot be a lap"), (
        out_lap.state_text)
    in_lap = stated_lap({"number": 3, "time_s": 593.754, "type": "in", "valid": True},
                        track_length_m=25_389.5)
    assert in_lap.valid is True and in_lap.state_text.startswith("in-lap")
    # a hand-built lap dict that carries no `state_text` is read by the same rule, never a second one
    from laps.authority import lap_state

    assert lap_state({"number": 4, "type": "timed", "valid": True, "reason": "crashed"}) is None, (
        "a valid flying lap's reason key is not its state — this is the defect the release is about")
    assert lap_state({"number": 3, "type": "in", "valid": True, "reason": "crashed"}) == "in-lap", (
        "a valid in-lap keeps its kind even when the analysis believed it hit something")
    assert lap_state({"number": 4, "type": "timed", "valid": False, "reason": "pit_entry"}) == (
        "invalid – pit entry")
    assert lap_state({"number": 4, "type": "timed", "valid": True, "impact": True}) == sentence
    assert lap_state({"number": 3, "type": "in", "valid": True, "impact": True,
                      "why_not": "an in-lap or a lap the recording stopped inside"}) == (
        f"in-lap; {sentence}")


def test_a_valid_in_lap_with_an_impact_still_says_it_is_an_in_lap() -> None:
    """The review's first case: the impact goes *beside* the kind, it does not take its place."""
    report = {
        "laps": [{"number": 3, "type": "in", "valid": True, "reason": None,
                  "validity_text": "valid", "reason_label": None,
                  "why_not": "an in-lap or a lap the recording stopped inside",
                  "state_text": "in-lap"}],
        "per_lap": [{"number": 3, "crashed": True, "why": "Crashed at 1744 m",
                     "crashes": [{"impact_m": 1744.0}]}],
    }
    apply_crash_labels(report)
    lap = report["laps"][0]
    assert lap["valid"] is True and lap["validity_text"] == "valid"
    assert lap["reason"] is None and lap["impact"] is True
    assert lap["state_text"] == f"in-lap; {IMPACT_TEXT}", lap["state_text"]
    assert "an in-lap or a lap the recording stopped inside" not in lap["state_text"], (
        "the generic kind phrase is said twice")


def test_a_valid_out_lap_still_says_out_lap_and_its_pit_word() -> None:
    """The review's second case: the pit exit is named, not replaced by `not a full lap`."""
    from laps.authority import lap_state

    lap = {"number": 1, "type": "out", "valid": True, "reason": "pit_exit",
           "validity_text": "valid", "reason_label": None,
           "why_not": "79.402 s cannot be a lap of 25,389.5 m"}
    # a row built by hand carries no `state_text`: the same rule derives it
    assert lap_state(lap) == "out-lap (pit exit); 79.402 s cannot be a lap of 25,389.5 m"
    assert "not a full lap" not in lap_state(lap)
    # ...and the row the Report builds carries the sentence the authority gave it
    report = {"laps": [{**lap, "state_text": lap_state(lap)}], "per_lap": []}
    apply_crash_labels(report)
    assert lap_state(report["laps"][0]) == "out-lap (pit exit); 79.402 s cannot be a lap of 25,389.5 m"


def test_an_impact_on_a_valid_lap_writes_no_reason_key() -> None:
    """`apply_crash_labels` on the lap the driver read as `valid` and Graphs read as `crashed`."""
    from core.serve import _validity_cell

    report = {
        "laps": [{"number": 4, "type": "timed", "valid": True, "reason": None,
                  "validity_text": "valid", "reason_label": None}],
        "per_lap": [{"number": 4, "crashed": True,
                     "why": "Crashed at Acque Minerali (2682 m, apex; hit at 2704 m); lost 96 km/h",
                     "crashes": [{"corner": "Acque Minerali", "corner_apex_m": 2682.0,
                                  "impact_m": 2704.0}]}],
    }
    apply_crash_labels(report)
    lap = report["laps"][0]
    # the validity answer did not move, and nothing writes a word that reads as an invalidity
    assert lap["valid"] is True
    assert _validity_cell(lap) == "valid"
    assert lap["reason"] is None, "the inference was written into the key that means 'thrown away'"
    assert not str(lap.get("reason_label") or "").startswith("invalid"), lap.get("reason_label")
    # ...the impact is stated as an explanation, in the one sentence every page prints
    assert lap["impact"] is True
    assert lap["state_text"] == IMPACT_TEXT
    from laps.authority import lap_state

    assert lap_state(lap) == IMPACT_TEXT
    # ...and the evidence that it is real is kept, with the corner it happened at
    assert lap["reason_source"] == "analysis/crash.py"
    assert lap["reason_detail"]["crash"]["impact_m"] == pytest.approx(2704.0)
    assert "Acque Minerali" in lap["reason_detail"]["why"]


def test_an_impact_on_an_invalid_lap_keeps_the_old_answer() -> None:
    """The two cases `test_g8` pins are untouched: no reason at all, and `game_invalid`."""
    report = {
        "laps": [{"number": 3, "type": "timed", "valid": False, "reason": None,
                  "validity_text": "invalid", "reason_label": None}],
        "per_lap": [{"number": 3, "crashed": True, "why": "Crashed at Kallenhard 1",
                     "crashes": [{"corner": "Kallenhard 1", "impact_m": 10501.9}]}],
    }
    apply_crash_labels(report)
    lap = report["laps"][0]
    assert lap["reason"] == "crashed" and not lap.get("impact")
    assert lap["reason_label"] == "invalid – crashed at Kallenhard 1"
    from laps.authority import lap_state

    # an invalid lap's state is its validity sentence; a hand-built row that carries none is read by
    # the same rule (`lap_state`), never by the reason key
    assert lap_state(lap) == "invalid"


# ------------------------------------------------ every lap of a real drive: chips vs the Report
@pytest.mark.parametrize("folder", REAL_FOLDERS, ids=lambda path: path.name)
def test_the_graphs_and_lines_chips_name_what_the_report_names(folder: Path, monkeypatch) -> None:
    """The driver's own test: every lap, the tick box says what the Report's row says.

    Three questions per lap, on both tabs that carry the tick boxes: **the same lap numbers**, **the
    same ★**, and **the same validity** — and, where the Report says `valid`, no chip may call the lap
    `crashed`. A SimHub recording carries no x/z, so its Lines tab draws no lap at all; that is the
    page saying so, which is a different answer from a wrong label, and it is checked as itself.
    """
    if not (folder / "session.json").is_file():
        pytest.skip(f"{folder.name}: {reason_missing}")
    report = build_report(folder)
    table = _table_rows(_report_page(folder))
    drawn = {int(lap["number"]): lap for lap in report["laps"]}
    best = report.get("best_lap")
    client = _client(folder, monkeypatch)
    problems: list[str] = []
    for tab in ("graphs", "lines"):
        page = client.get(f"/session/{folder.name}?tab={tab}").text
        chips = _chips(page)
        if not chips:
            assert "No x/z positions" in page, f"{tab}: no tick boxes and no sentence saying why"
            continue
        expected = sorted(number for number, lap in drawn.items() if lap.get("type") == "timed")
        if sorted(chips) != expected:
            problems.append(f"{tab}: tick boxes for {sorted(chips)}, the timed laps are {expected}")
        for number in expected:
            chip = chips[number]
            row = table[number]
            if chip["star"] != (number == best):
                problems.append(f"{tab} lap {number}: ★ is {chip['star']}, best lap is {best}")
            if chip["star"] != row["star"]:
                problems.append(f"{tab} lap {number}: ★ is {chip['star']}, the Report's row "
                                f"carries {row['star']}")
            if row["validity"] != "valid":
                # the validity sentence leads the chip. For a lap whose validity is **not known** the
                # impact the analysis found may follow it (`validity not known; hit something`): the
                # crash is never hidden (G28), and "lap still valid" is not claimed there.
                if not chip["said"].startswith(row["validity"]):
                    problems.append(f"{tab} lap {number}: the Report says {row['validity']!r} and "
                                    f"the chip says {chip['said']!r}")
            else:
                if _reads_as_a_verdict(chip["said"]):
                    problems.append(f"{tab} lap {number}: a valid lap reads {chip['said']!r}")
                from laps.authority import lap_state

                if chip["said"] != (lap_state(drawn[number]) or ""):
                    problems.append(f"{tab} lap {number}: the page says {chip['said']!r} and the "
                                    f"authority says {lap_state(drawn[number])!r}")
    assert not problems, "\n".join(problems)


@pytest.mark.parametrize("folder", REAL_FOLDERS, ids=lambda path: path.name)
def test_the_legend_and_the_session_tab_say_the_same_thing(folder: Path, monkeypatch) -> None:
    """One answer per lap on the rest of the page: the colour legend, the strip and the table.

    The legend under the tick boxes, the Session tab's lap strip and its lap table are the other
    three places a lap's state is spelled. Each of them must agree with the Report's row for the same
    lap — the validity sentence when the lap is invalid, the impact sentence or nothing when it is
    valid — and none of them may call a valid lap crashed. The table's validity cell keeps its short
    `valid`/`invalid` word (the sentence is on the Report and History); what it may not do is disagree
    about *which* laps are valid.
    """
    if not (folder / "session.json").is_file():
        pytest.skip(f"{folder.name}: {reason_missing}")
    report = build_report(folder)
    table = _table_rows(_report_page(folder))
    client = _client(folder, monkeypatch)
    problems: list[str] = []

    def check(where: str, number: int, text: str) -> None:
        """One printed answer against the Report's row for the same lap.

        A valid lap has more to say than its validity — the strip prints its kind, the legend its
        time — so the rule for one is the hard one: nothing that reads as a verdict, ever, and a lap
        the driver knows as an in- or an out-lap must still say so (the review's ruling: the pit-lane
        vocabulary may not disappear, and `not a full lap` is never the answer for a pit lap). For an
        invalid lap the page must print the sentence the Report prints.
        """
        if number not in table:
            return
        if table[number]["validity"] == "valid":
            if _reads_as_a_verdict(text):
                problems.append(f"{where} lap {number}: the Report says 'valid', the page says "
                                f"{text!r}")
            if table[number]["type"] in ("in", "out"):
                kind = "in-lap" if table[number]["type"] == "in" else "out-lap"
                if kind not in text:
                    problems.append(f"{where} lap {number}: the Report says it is an {kind} and "
                                    f"the page says {text!r}")
                if text.strip() == "not a full lap":
                    problems.append(f"{where} lap {number}: a pit lap described as {text!r}")
        elif table[number]["validity"] not in text:
            problems.append(f"{where} lap {number}: the Report says {table[number]['validity']!r} "
                            f"and the page says {text!r}")

    for tab in ("graphs", "lines"):
        page = client.get(f"/session/{folder.name}?tab={tab}").text
        for number, text in _legend(page).items():
            check(f"{tab} legend", number, text)
    session = client.get(f"/session/{folder.name}?tab=session").text
    for number, row in _strip(session).items():
        check("session strip", number, row["why"])
        if number in table and row["star"] != (number == report.get("best_lap")):
            problems.append(f"session strip lap {number}: ★ is {row['star']}")
    for number, row in _table_rows(session).items():
        if number not in table:
            continue
        if (row["validity"] == "valid") != (table[number]["validity"] == "valid"):
            problems.append(f"session table lap {number}: validity {row['validity']!r} against the "
                            f"Report's {table[number]['validity']!r}")
        if table[number]["validity"] == "valid":
            # the why column carries the same sentence; a `not a full lap` here is only allowed for a
            # lap that is not a pit lap (its rows are short or lost), never for an in- or an out-lap
            if _reads_as_a_verdict(row["why"]):
                problems.append(f"session table lap {number}: the Report says 'valid' and the "
                                f"why column says {row['why']!r}")
            if table[number]["type"] in ("in", "out") and row["why"].strip() == "not a full lap":
                problems.append(f"session table lap {number}: a pit lap described as {row['why']!r}")
    assert not problems, "\n".join(problems)


@pytest.mark.skipif(not (NEW_1437 / "session.json").is_file(), reason=reason_missing)
def test_the_1437_drive_names_lap_3_an_in_lap_and_lap_1_an_out_lap(monkeypatch) -> None:
    """The two laps the review named, by number, on the page that lost them.

    * lap **3**, a valid **in-lap** that the analysis believes hit something: the pages used to say
      `an in-lap or a lap the recording stopped inside`, then (in the first form of this fix) only
      `hit something, lap still valid`. Now the kind comes first and the impact beside it:
      `in-lap; hit something, lap still valid`.
    * lap **1**, a valid **out-lap** that left the pit lane: the pages used to say `pit_exit`, then
      `not a full lap`. Now: `out-lap (pit exit)` followed by the lap's own measurement.

    Laps 1 and 3 are what the review named, so they are named here — and a copy of that drive that no
    longer has one of them skips with the numbers it does have, instead of raising `KeyError`.
    """
    report = build_report(NEW_1437)
    rows = _by_number(report)
    _require_laps(NEW_1437, rows, (1, 3))
    in_lap, out_lap = rows[3], rows[1]
    assert (in_lap["type"], in_lap["valid"], in_lap["impact"]) == ("in", True, True)
    assert (out_lap["type"], out_lap["valid"], out_lap["reason"]) == ("out", True, "pit_exit")
    from core.session import list_session_folders
    from laps import pb as laps_pb
    from laps.authority import lap_state
    from laps.classify import VALIDITY_NOT_KNOWN

    # G45: **where the drive's native recording is on disk** (the rig's `sessions/` holds every
    # folder) the record states whether the game accepted these laps, and the sentences read exactly
    # as before. On a copy that sits alone here, a SimHub lap the record cannot answer says
    # `validity not known` — and the impact the analysis found is still printed beside it, without
    # "lap still valid", which nothing on file says.
    record = laps_pb.record_copy(NEW_1437, folders=list_session_folders(NEW_1437.parent))
    answered = set() if record is None else set(
        (laps_pb.record_laps(NEW_1437, folders=list_session_folders(NEW_1437.parent)) or (None, {}))[1])
    known_in, known_out = 3 in answered, 1 in answered
    assert lap_state(in_lap) == (f"in-lap; {IMPACT_TEXT}" if known_in else
                                 f"in-lap; {VALIDITY_NOT_KNOWN}; hit something"), lap_state(in_lap)
    assert lap_state(out_lap).startswith("out-lap (pit exit); 79.402 s cannot be a lap"), (
        lap_state(out_lap))
    assert (VALIDITY_NOT_KNOWN in lap_state(out_lap)) is (not known_out), lap_state(out_lap)
    client = _client(NEW_1437, monkeypatch)
    session = client.get(f"/session/{NEW_1437.name}?tab=session").text
    strip = _strip(session)
    in_sentence = (f"in-lap; {IMPACT_TEXT}" if known_in
                   else f"in-lap; {VALIDITY_NOT_KNOWN}; hit something")
    assert strip[3]["why"] == in_sentence, strip[3]
    assert strip[1]["why"].startswith("out-lap (pit exit)"), strip[1]
    table = _table_rows(session)
    assert table[3]["why"] == in_sentence, table[3]
    assert table[1]["why"].startswith("out-lap (pit exit)"), table[1]
    assert "an in-lap or a lap the recording stopped inside" not in strip[3]["why"]
    assert table[1]["why"] != "not a full lap"


@pytest.mark.skipif(not (OLD / "session.json").is_file(), reason=reason_missing)
def test_the_best_lap_itself_never_reads_crashed(monkeypatch) -> None:
    """The driver's sentence, on the drive where the **★ itself** was hit: `10 ★ crashed`.

    The old SimHub folder's lap 10 is the best lap of the session, the game accepted it, and the
    analysis believes it hit something — on the base commit its tick box reads `10 ★ crashed` while
    the Report's row says `valid`. This is `8 ★ crashed` from the Sebring report, in the development checkout.
    """
    report = build_report(OLD)
    best = report.get("best_lap")
    rows = _by_number(report)
    if best is None:
        pytest.skip(f"{OLD.name}: the drive has no best lap, so there is no ★ to check")
    best = int(best)
    _require_laps(OLD, rows, (best,))
    lap = rows[best]
    assert lap["valid"] is True and lap["impact"] is True, lap
    # G45: the game's verdict is the record's where the drive's native recording is on disk, and
    # `validity not known` where this copy sits alone (`.scratch/old/` holds the 16:04 window only) —
    # a SimHub window's own `valid: true` is its default, not the game's answer. Either way the lap
    # is **not** called invalid and no word of the crash's inference reaches its validity.
    assert lap["validity_text"] in ("valid", "validity not known"), lap
    assert lap["reason"] is None
    impact_sentence = (IMPACT_TEXT if lap["validity_text"] == "valid"
                       else f"{VALIDITY_NOT_KNOWN}; hit something")
    client = _client(OLD, monkeypatch)
    for tab in ("graphs", "lines"):
        page = client.get(f"/session/{OLD.name}?tab={tab}").text
        chips = _chips(page)
        if not chips:
            assert "No x/z positions" in page, tab
            continue
        chip = chips[best]
        assert chip["star"] is True, f"{tab}: the ★ left lap {best}"
        assert "crashed" not in chip["said"] and "invalid" not in chip["said"], (tab, chip)
        assert chip["said"] == impact_sentence, (tab, chip)
    # ...and every other lap of that drive the analysis believes hit something reads the same way,
    # without the ★ — read from the Report, because which laps those are is the drive's answer
    others = [row for row in report["laps"]
              if row.get("impact") is True and row["valid"] is True
              and int(row["number"]) != best and row["type"] == "timed"]
    if not others:
        pytest.skip(f"{OLD.name}: the ★ lap is the only lap of this drive the analysis believes hit "
                    f"something, so there is no second impacted lap to check")
    graphs = _chips(client.get(f"/session/{OLD.name}?tab=graphs").text)
    for row in others:
        number = int(row["number"])
        assert number in graphs, f"graphs: the impacted lap {number} has no tick box"
        assert graphs[number]["star"] is False, f"graphs: lap {number} wears the ★"
        assert graphs[number]["said"] == (
            IMPACT_TEXT if row["validity_text"] == "valid"
            else f"{VALIDITY_NOT_KNOWN}; hit something"), (number, graphs[number])
        assert "crashed" not in graphs[number]["said"]


@pytest.mark.skipif(not (IMOLA_SIMHUB / "session.json").is_file(), reason=reason_missing)
def test_the_measured_lap_of_the_rig_reads_valid_on_every_tab(monkeypatch) -> None:
    """The defect, on the lap that carries it: Imola SimHub lap 4 is `timed, valid` everywhere.

    `analysis/crash.py` believes the car hit something at Acque Minerali on this lap and the game
    accepted it, which is exactly the shape of the driver's Sebring report. On the base commit the
    Graphs tick box read `4 crashed` while the Report's row read `valid`; the Session table read
    `valid | crashed`. All three now say `valid` — and the impact is stated as an explanation.

    Lap 4 is the only lap named here: it is what the report is about, and it is on every copy of the
    drive. The rest — the invalid laps, and the sentence each of them carries — is read from the
    Report this copy builds, because the driver deleted laps (G9): on the rig this drive
    lost laps 1 and 2, and the `for number in (2, 6, 7)` this test used to loop over raised
    `KeyError: 2` there while the defect itself was fine.
    """
    report = build_report(IMOLA_SIMHUB)
    rows = _by_number(report)
    _require_laps(IMOLA_SIMHUB, rows, (MEASURED_LAP,))
    lap = rows[MEASURED_LAP]
    assert lap["type"] == "timed" and lap["valid"] is True
    assert lap["validity_text"] == "valid"
    assert lap["impact"] is True, "the analysis no longer finds the impact — the test is stale"
    assert lap["reason"] is None
    client = _client(IMOLA_SIMHUB, monkeypatch)
    graphs = client.get(f"/session/{IMOLA_SIMHUB.name}?tab=graphs&laps={MEASURED_LAP}").text
    assert _chips(graphs)[MEASURED_LAP]["said"] == IMPACT_TEXT
    legend = _legend(graphs)[MEASURED_LAP]
    assert "crashed" not in legend and IMPACT_TEXT in legend, legend
    session = client.get(f"/session/{IMOLA_SIMHUB.name}?tab=session").text
    assert _strip(session)[MEASURED_LAP]["why"] == IMPACT_TEXT
    table = _table_rows(session)[MEASURED_LAP]
    assert table["validity"] == "valid" and table["why"] == IMPACT_TEXT, table
    # the invalid laps of the same drive keep the words they had, on the same pages — read from the
    # Report, so a lap the driver deleted is simply not here to check rather than a KeyError
    invalid = [row for row in rows.values() if row.get("valid") is False]
    if not invalid:
        pytest.skip(f"{IMOLA_SIMHUB.name}: the drive has no invalid lap, so there is no "
                    f"invalid-lap sentence to check — its laps are {sorted(rows)}, deleted laps "
                    f"{facts(IMOLA_SIMHUB)['deleted'] or 'none'}")
    chips, strip = _chips(graphs), _strip(session)
    problems: list[str] = []
    for row in sorted(invalid, key=lambda item: int(item["number"])):
        number, sentence = int(row["number"]), row["validity_text"]
        if sentence is None or not sentence.startswith("invalid"):
            problems.append(f"lap {number}: the Report gives an invalid lap no invalid sentence "
                            f"({sentence!r})")
            continue
        if number in chips:
            if chips[number]["said"] != sentence:
                problems.append(f"graphs lap {number}: the Report says {sentence!r} and the tick "
                                f"box says {chips[number]['said']!r}")
        elif row["type"] == "timed":
            problems.append(f"graphs lap {number}: a timed lap with no tick box")
        if number in strip and strip[number]["why"] != sentence:
            problems.append(f"session strip lap {number}: the Report says {sentence!r} and the "
                            f"strip says {strip[number]['why']!r}")
    assert not problems, "\n".join(problems)
    # ...and specifically the sentence a `crashed (inferred)` lap wore before the release: a lap the
    # game threw away says exactly what it said, on the tick box and on the strip
    crashed = [row for row in invalid if str(row.get("reason_label") or "").startswith(
        "invalid – crashed")]
    for row in crashed:
        number = int(row["number"])
        assert row["validity_text"] == CRASHED_SENTENCE, row["validity_text"]
        if number in chips:                 # a lap that is not `timed` has no tick box (checked above)
            assert chips[number]["said"] == CRASHED_SENTENCE, (number, chips[number])
        assert strip[number]["why"] == CRASHED_SENTENCE, (number, strip[number])
    if not crashed:
        pytest.skip(f"{IMOLA_SIMHUB.name}: the invalid-lap words were checked on lap(s) "
                    f"{[int(row['number']) for row in invalid]}, but none of them is a crashed "
                    f"(inferred) one, so that sentence is not exercised on this copy of the drive")
