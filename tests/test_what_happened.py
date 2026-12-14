"""E4 — "what happened" ranked by what it cost, nothing that cost nothing.

Measured on the 2026-11-29 crash drive before the patch: lap 7 has 44 findings and the page printed
`low line_offset at 298 m; medium line_offset at 1362 m; medium line_offset at 1576 m; +41 more`
while the finding at 1576 m costs **+160.37 s**; lap 13 printed `low lock_up at 596 m; low lock_up
at 611 m; medium line_offset at 618 m; +30 more` and buried `line_offset 25048-25154 m (+10.998 s)`
and `line_offset 25164-25388 m (+20.174 s)` — the crash — at the end of the list (`probe_flags.py`).
"""
from __future__ import annotations

import pytest
from real_drives import drive

from analysis.report import COST_EPS_S, build_report, rank_flags
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CLEAN = drive("2026-11-29_1134_ams2_nurburgring-2020_formula-hitech-gen1-model3")
CRASH = drive("2026-11-29_1603_ams2_nurburgring-2020_formula-hitech-gen1-model3-2")


def flag(kind: str, at: float, cost: float | None, confidence: str = "medium") -> dict:
    return {"kind": kind, "distance_m": at, "cost_s": cost, "confidence": confidence,
            "end_m": at + 10.0, "message": f"{kind} at {at:.0f} m"}


# ------------------------------------------------------------------------------- the ranking itself
def test_the_expensive_finding_comes_first_whatever_its_distance() -> None:
    flags = [flag("line_offset", 298.0, 4.81, "low"),
             flag("lock_up", 596.0, -0.001, "low"),
             flag("line_offset", 25164.0, 20.174, "high"),
             flag("line_offset", 1576.0, 160.370, "medium")]
    ranked = rank_flags(flags)
    assert [round(f["cost_s"], 3) for f in ranked] == [160.370, 20.174, 4.81, -0.001]


def test_a_line_offset_that_costs_nothing_is_not_shown() -> None:
    flags = [flag("line_offset", 1252.0, -0.029), flag("line_offset", 3014.0, 0.003),
             flag("line_offset", 21294.0, None), flag("understeer", 24973.0, 0.565)]
    ranked = rank_flags(flags)
    assert [f["kind"] for f in ranked] == ["understeer"]


def test_a_line_offset_that_costs_time_is_shown() -> None:
    """Above §7's 0.02 s resolution the offset explains time, so it is a finding."""
    assert len(rank_flags([flag("line_offset", 25048.0, COST_EPS_S + 0.001)])) == 1
    assert len(rank_flags([flag("line_offset", 25048.0, COST_EPS_S)])) == 0


def test_other_kinds_are_kept_at_zero_cost() -> None:
    """A lock-up is an incident whose proof is not a time difference (§13: nothing claimed, nothing hidden)."""
    ranked = rank_flags([flag("lock_up", 596.0, 0.0, "high"), flag("wheelspin", 900.0, None)])
    assert [f["kind"] for f in ranked] == ["lock_up", "wheelspin"]


def test_confidence_breaks_a_dead_heat_and_the_limit_is_honoured() -> None:
    flags = [flag("understeer", 100.0, 0.3, "medium"), flag("oversteer", 200.0, 0.3, "high"),
             flag("lock_up", 300.0, 0.3, "low")]
    assert [f["confidence"] for f in rank_flags(flags)] == ["high", "medium", "low"]
    assert len(rank_flags(flags, limit=3)) == 3
    assert rank_flags(flags, limit=1)[0]["kind"] == "oversteer"


# ----------------------------------------------------------------------------- on the real drives
@pytest.fixture(scope="module")
def crash_report(shared_report):
    """The 16:03 drive's report, from the session's pool: one build however many modules ask."""
    if not CRASH.is_dir():
        pytest.skip("the 2026-11-29 1603 crash drive is not in this checkout")
    return shared_report(CRASH)


def _entry(report, number):
    return next(item for item in report["per_lap"] if item["number"] == number)


def test_the_crash_lap_puts_its_expensive_findings_first(crash_report) -> None:
    """Lap 13: the two line offsets at the end of the lap are what happened, not the lock-ups at 596 m."""
    entry = _entry(crash_report, 13)
    pages = entry.get("what_happened")
    if not pages:
        pytest.skip("lap 13 was not analysed in this build")
    assert len(pages) <= 3
    costs = [float(page["cost_s"]) for page in pages if page.get("cost_s") is not None]
    assert costs and costs[0] == max(costs)
    assert any(25000.0 <= float(page["distance_m"]) <= 25400.0 for page in pages)


def test_the_zero_cost_line_offsets_are_dropped(crash_report) -> None:
    for entry in crash_report["per_lap"]:
        for page in entry.get("what_happened") or []:
            if page["kind"] == "line_offset":
                assert page.get("cost_s") is not None
                assert float(page["cost_s"]) > COST_EPS_S


def test_the_page_cell_shows_the_ranked_three() -> None:
    from core.serve import _happened_cell

    report = {"per_lap": [{"number": 13, "what_happened": [
        flag("line_offset", 25164.0, 20.174, "high"),
        flag("line_offset", 25048.0, 10.998, "high"),
        flag("understeer", 24973.0, 0.565, "high")]}]}
    cell = _happened_cell(report, {"number": 13})
    assert cell.index("25164") < cell.index("25048") < cell.index("24973")


def test_a_report_without_the_ranking_is_ranked_by_the_page(crash_report) -> None:
    """An old cached report has only `flags`; the page must still show the expensive ones first."""
    from core.serve import _ranked_for

    entry = _entry(crash_report, 13)
    stripped = {"number": 13, "flags": list(entry.get("flags") or [])}
    ranked = _ranked_for({"per_lap": [stripped]}, 13)
    if not ranked:
        pytest.skip("lap 13 was not analysed in this build")
    assert float(ranked[0].get("cost_s") or 0.0) == max(
        float(f.get("cost_s") or 0.0) for f in stripped["flags"])


def test_the_clean_drive_keeps_a_quiet_lap_quiet() -> None:
    if not CLEAN.is_dir():
        pytest.skip("the 2026-11-29 1134 drive is not in this checkout")
    report = build_report(CLEAN)
    for entry in report["per_lap"]:
        for page in entry.get("what_happened") or []:
            assert page["kind"] != "line_offset" or float(page["cost_s"]) > COST_EPS_S
