"""G48 — a join may not step sideways: the ideal's pen moves along the road, not across it.

The rig's v0.3.28 check (2026-12-06) measured the failure this file exists for, on Sebring 12:45-3:
**4 of 20 joins stepped 1.1–3.0 m sideways while moving 0.09–0.26 m along the road**, all on
straights, all `switch_kind: closest`, three exactly on sector boundaries — "the ideal makes small
kinks where it should just be a straight line" (the driver, with three screenshots). v0.3.24's worst
sideways step was 0.28 m, so this was a regression, and it is the same defect on the repository's
drives: **4 joins per Nordschleife window**, `step_side_m` 1.47 / 1.30 / 0.77 / 0.59 m against
`step_along_m` ≤ 0.14 m, `switch_m` exactly on the boundary (23 000, 22 800, 22 000, 12 000 m).

The cause: `core.ideal_joins.nearest_meeting` took the *closest approach* whose pair gap was inside
`MEET_MAX_M` — a 3 m allowance that exists for **refusing** a join, used as the step a **drawing**
may make. The two lines really do come within 0.03–0.27 m of each other 55–230 m along the road
inside the same two sectors, so the fix is to move the switch to that place (`JOIN_STEP_MAX_M`, 0.3 m)
and to refuse and name the join where no such place exists; the sector's **time** does not move, so
the ideal lap's own number does not change (440.732 s on the family corpus and 443.313 s on the two
windows, before and after).

**The measure, and why it is two clauses.** A drawn step's `step_side_m` is the part across the road
and `step_along_m` the part along it. A *kink* is a step whose sideways part dominates — the rig's 4
are 1.1–3.0 m across against ≤ 0.26 m along. A step that is mostly *along* the road is a different
thing: at 18 800 m both Nordschleife windows have a 19.96 m sideways move over 48 m of road, because
one lap's own rows are sparse there and the line is a **chord** across a bend (the same two points on
v0.3.28, and the jump measure does not flag it either). A rule written as "sideways over 0.3 m"
alone would fail on that chord and say nothing about the kink, so the test asks both clauses:
`step_side_m > 0.3` **and** `step_side_m > step_along_m`.

What this file cannot prove: that the rig's own Sebring folder behaves the same — that folder is not
in the repository, and its pool is 37 drives where this one has five. The rig must run
`rig-steps-check.py` on it and read `step_side_m` for its 20 joins.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

import real_drives as rd
from analysis import theory
from core import ideal_overlay as overlay

#: The rig's own threshold, in metres: a join may not move the pen further than this **across** the
#: road. It is the value the driver's check measured with (`rig-steps-check.py` prints every join at
#: 0.5 m and their message asks for 0.3), and `core.ideal_joins.JOIN_STEP_MAX_M` is the same number on
#: the drawing side — this test is the page-side proof that the two agree.
JOIN_STEP_MAX_M = 0.3

NORD_1603 = rd.drive("2026-11-29_1603_ams2_nurburgring-2020_formula-hitech-gen1-model3-2")
NORD_1134 = rd.drive("2026-11-29_1134_ams2_nurburgring-2020_formula-hitech-gen1-model3")

needs_1603 = rd.needs(NORD_1603, "the 2026-11-29 16:03 Nordschleife drive")
needs_1134 = rd.needs(NORD_1134, "the 2026-11-29 11:34 Nordschleife drive")


def kinks(entry: dict, limit_m: float = JOIN_STEP_MAX_M) -> list[dict]:
    """The joins whose pen moves **across** the road by more than it moves along it, over `limit_m`.

    The rig's fault in one function: `step_side_m` is the across part, `step_along_m` the along one,
    and a step that is mostly along the road is the line being drawn over a stretch whose own rows
    are sparse — a chord, not a kink (see the module docstring). Both clauses are needed, and the
    second is what keeps this measure honest on a drive with a coarse stretch in it.
    """
    found = []
    for join in entry.get("joins") or []:
        side = join.get("step_side_m")
        along = join.get("step_along_m")
        if side is None or along is None:
            continue
        if float(side) > limit_m and float(side) > float(along):
            found.append(join)
    return found


def _line(folder: Path, folders: list[Path]) -> tuple[dict, Any]:
    """The drawn ideal for `folder` over `folders`, and the ideal itself — no caches shared with a page."""
    from analysis import timeloss
    from laps import pb as pb_mod
    from laps.read import clear_cache

    clear_cache()
    pb_mod.forget()
    theory.forget()
    timeloss.clear_caches()
    ideal = theory.theoretical_best(folder, folders=list(folders))
    assert ideal is not None, f"{Path(folder).name}: no ideal lap over {len(folders)} folders"
    drawn = overlay.build_line(ideal, folder, folders=list(folders))
    assert drawn.entry is not None, drawn.reason
    return drawn.entry, ideal


def _join_kept_the_time(folder: Path, entry: dict, ideal: Any) -> None:
    """A join moves the **line**, never the time a sector contributes — the property, no number.

    v0.3.30 replaced a pinned `443.313 s` here. That number was the repository's pool's, and a pool is
    not a rule: the rig's own pool gained a 7:17.330 PB drive before its v0.3.29 check and the same
    ideal lap then reads **441.922 s** there, so the pin failed on the rig while every join was
    correct (rig 2026-12-07, item 2). What the drawn line is allowed to change is where it runs. So
    the three things that would move if a join ever touched the time are held to each other, on
    whatever pool the machine has:

    * the ideal lap's own time is the sum of its own sectors' times (it *is* that sum: the line is a
      splice of the sectors, and the splice must not add or lose a millisecond);
    * the drawn entry carries exactly that time (`build_line` copies `ideal.time_s` — the page's
      legend and the Report's sentence come from the same number);
    * and the sectors the line **did** draw add up to it again, so a join cannot re-time a stretch
      on its way into the payload (`sectors_drawn` says every sector was drawable here).
    """
    total = float(ideal.time_s)
    parts = sum(float(sector.time_s) for sector in ideal.sectors)
    assert total == pytest.approx(parts, abs=0.05), (
        f"{folder.name}: the ideal lap's own time is {total:.3f} s and its {len(ideal.sectors)} "
        f"sectors add up to {parts:.3f} s — a join moved the time and not the line")
    assert float(entry["time_s"]) == pytest.approx(total, abs=1e-6), (
        f"{folder.name}: the drawn line reads {float(entry['time_s']):.3f} s where the ideal lap is "
        f"{total:.3f} s: the page and the Report would print two numbers")
    if int(entry["sectors_drawn"]) == len(ideal.sectors):
        drawn = sum(float(row["time_s"]) for row in entry["sectors"])
        assert drawn == pytest.approx(total, abs=0.05), (
            f"{folder.name}: the sectors the line drew add up to {drawn:.3f} s, the ideal lap is "
            f"{total:.3f} s — a join re-timed the stretch it drew")


# ---------------------------------------------------------------------------------------- the measure
def test_the_measure_names_the_rigs_four_kinks() -> None:
    """The test's own test: the rig's four joins are kinks and a chord is not.

    The numbers are the rig's v0.3.28 payload on Sebring 12:45-3 (across, then along), and the chord
    is the repository's 18 800 m step, which no rule of this file may call a kink.
    """
    joins = [{"step_side_m": 3.0, "step_along_m": 0.26},
             {"step_side_m": 2.3, "step_along_m": 0.11},
             {"step_side_m": 1.9, "step_along_m": 0.14},
             {"step_side_m": 1.1, "step_along_m": 0.09},
             {"step_side_m": 19.96, "step_along_m": 47.99},
             {"step_side_m": 0.29, "step_along_m": 0.13}]
    assert len(kinks({"joins": joins})) == 4, kinks({"joins": joins})
    assert kinks({"joins": joins[4:]}) == [], "a chord along the road is not a kink"


# ------------------------------------------------------------------------------------ the real pools
@needs_1603
def test_the_1603_drives_family_has_no_kink_in_any_join() -> None:
    """The drive's whole family — every window of the track the repository carries — and no kink.

    v0.3.28: **1** kink (12 000 m, 0.59 m across against 0.14 m along) and on a two-window corpus
    **4** (23 000, 22 800, 22 000, 12 000 m, 1.47 / 1.30 / 0.77 / 0.59 m). The corpus is the family
    `laps.pb.identity` gives, which on the rig is 37 drives and here is five, so this assertion is the
    same claim on both machines.
    """
    family = [Path(folder) for folder in rd.same_track(NORD_1603)]
    entry, _ideal = _line(Path(NORD_1603), family)
    found = kinks(entry)
    assert not found, (
        f"{len(found)} join(s) step sideways by more than {JOIN_STEP_MAX_M} m over {len(family)} "
        f"folders: " + ", ".join(f"d={j['d']:.0f} side={j['step_side_m']:.2f} along={j['step_along_m']:.2f}"
                                 for j in found))


@needs_1603
@needs_1134
def test_the_two_windows_together_have_no_kink_in_any_join() -> None:
    """The two 2026-11-29 windows as one corpus — the shape that reproduced the rig's four here.

    v0.3.28 measured **4** kinks on both drives over these two folders (the rig's own four on
    Sebring) and v0.3.29 measures **0**, each 0.19–0.29 m across after the switch moved 55–230 m
    along the road to the place the two lines really touch. The ideal's time must not move with
    them: a join moves the **line**, never the sector's time.

    That last sentence is what is asserted, and v0.3.30 stopped asserting it as a number (rig
    2026-12-07, item 2). The repository's pool answers **443.313 s** and always did; the rig's pool
    gained a 7:17.330 PB drive before its v0.3.29 check, so the same splice answers **441.922 s**
    there and the pinned number failed while every join was right. A pool may change which lap wins
    a sector, so the number is the pool's and the property is the rule: `_join_kept_the_time` holds
    the ideal's time to the sum of its own sectors' times, the drawn entry to that time, and the
    sectors the line drew to it again. Both 443.313 s and 441.922 s pass it.
    """
    corpus = [Path(NORD_1134), Path(NORD_1603)]
    for folder in corpus:
        entry, ideal = _line(folder, corpus)
        found = kinks(entry)
        assert not found, (
            f"{folder.name}: {len(found)} join(s) step sideways by more than {JOIN_STEP_MAX_M} m: "
            + ", ".join(f"d={j['d']:.0f} side={j['step_side_m']:.2f} along={j['step_along_m']:.2f}"
                        for j in found))
        _join_kept_the_time(Path(folder), entry, ideal)
