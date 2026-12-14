"""G48 — the rig's drawn-jump measure, as a test: the ideal line never jumps across the map.

The rig's v0.3.27 check (2026-12-06) measured the failure this file exists for:

  * on Sebring the drawn ideal **jumps 43.6 m in one step** at T9 (2 815.1 -> 2 815.6 m) and draws a
    triangle outside both laps — the driver: *"this corner has even become worse … always fixing
    something every time"*;
  * `band_shift_m` 0.14 and `band_wide` 0 were **fine**: the band numbers were right and the line was
    not, so no band test could have caught it;
  * the cause is that the splice was made **by lap distance**: in a hairpin the two laps' distance axes
    disagree by 44–54 m on the rig, so the pen moved from one lap's line to the other's between two
    stations that are not the same place.

The measure is the rig's own, the v0.3.27 `rig-jumps-check.py`, kept in one function here:

    a drawn step is a jump when  |d(x,z)| > 3 * max(d(distance), 1 m)  **and**  |d(x,z)| > 5 m

(the first clause is the shape ratio the rig uses everywhere, the second keeps a decimation step on a
hairpin's inside line from counting). It reads the payload's own arrays — `distance_m`, `x_m`, `z_m` —
so it measures what the page draws and nothing else.

**The fixtures and their numbers.** Both are `tests/test_g48_band_hairpin.py`'s stadium, built here at
two widths of the wide lap's hairpin line (its `WIDE_M`, the metres the second lap goes outside the
first through the 180° turn), because the axis disagreement that breaks the splice is `pi * WIDE_M`
made visible at the apex:

| fixture | apex on each lap's own axis | drawn jumps on v0.3.27 (`4a731b5`) | after v0.3.28 |
| --- | --- | --- | --- |
| `WIDE_M = -12` (the shipped fixture) | 21.4 m apart | **1**, 42.4 m at 824.9 -> 825.0 m | 0 |
| `WIDE_M = -26` (widened to the rig's shape) | **49.7 m apart** (the rig's 44–54 m) | **1**, **102.8 m** at 997.4 -> 997.5 m | 0 |

The v0.3.27 run is measured, not assumed: `git worktree add ../head 4a731b5` and the same harness
(`tmp/baseline.py`) on that checkout, where the payload's own `joins` could name only one of the two
switches — the 42.4 m jump happened where a sector had been starved and **no join was recorded at
all**, which is why the rig could see a 43.6 m step and no join beside it.

What these tests cannot prove: that the rig's own Sebring file behaves the same — that folder is not in
the repository. The rig must re-run `rig-jumps-check.py` on its drive.
"""

from __future__ import annotations

import math
from pathlib import Path

import pytest
import test_g48_band_hairpin as hairpin

from analysis import theory, track_limits
from core import ideal_joins
from core import ideal_overlay as overlay

#: The widened fixture's `WIDE_M`: `pi * 26 m` of extra line through the turn, which puts the two
#: laps' names for the apex 49.7 m apart — inside the rig's 44-54 m band (measured, see the table).
WIDE_RIG_M = -26.0


# ------------------------------------------------------------------------------- the rig's measure
def jumps(distance: list[float], xs: list[float], zs: list[float]) -> list[tuple[float, float, float]]:
    """Every step the rig calls a jump: `(from_m, to_m, step_m)`, exactly `rig-jumps-check.py`'s rule.

    *"a drawn step longer than 3× its distance step and over 5 m"* (the rig's own words in the G48
    section of its 2026-12-06 check). Kept as a function of the payload's three arrays so a test, the
    page's own script and the rig's script can be compared number for number.
    """
    out: list[tuple[float, float, float]] = []
    for index in range(1, len(distance)):
        step = math.hypot(float(xs[index]) - float(xs[index - 1]),
                          float(zs[index]) - float(zs[index - 1]))
        along = float(distance[index]) - float(distance[index - 1])
        if step > 3.0 * max(along, 1.0) and step > 5.0:
            out.append((round(float(distance[index - 1]), 1),
                        round(float(distance[index]), 1), round(step, 1)))
    return out


def test_the_measure_names_the_rigs_43_m_step_and_clears_a_driven_line() -> None:
    """The test of the test: the rig's rule catches a 43 m step and passes a recorded line.

    A 43 m step at half a metre of road is the rig's Sebring T9 fault; the same step spread over 40 m
    of road is a line — that is the whole difference the rule is asked to see. Without this, a
    `jumps()` that returned `[]` for everything would make every other test in this file pass.
    """
    straight = [0.0, 100.0, 101.0, 140.0, 141.0]
    xs = [0.0, 0.0, 43.0, 43.0, 43.0]
    zs = [0.0, 0.0, 0.0, 0.0, 0.0]
    found = jumps(straight, xs, zs)
    assert found == [(100.0, 101.0, 43.0)], found
    # ... and the same move spread over 40 m of road is the line the driver drove, not a jump
    assert jumps([0.0, 100.0, 140.0], [0.0, 0.0, 43.0], [0.0, 0.0, 0.0]) == []
    # ... and a decimation step on a hairpin's inside line is not one either (the 5 m clause)
    assert jumps([0.0, 4.0], [0.0, 4.0], [0.0, 3.0]) == []


# ------------------------------------------------------------------------------------- the fixtures
@pytest.fixture(autouse=True)
def fresh(tmp_path_factory):
    """Every test answers from its own grid store and its own caches."""
    theory.set_store_directory(tmp_path_factory.mktemp("grids"))
    hairpin._clear()
    yield
    theory.forget()
    theory.set_store_directory(None)
    hairpin._clear()


def _shape(tmp_path: Path, wide_m: float) -> Path:
    """The hairpin fixture at `wide_m` — `test_g48_band_hairpin._sebring_shape`, one width over."""
    saved = hairpin.WIDE_M
    hairpin.WIDE_M = float(wide_m)
    try:
        base = tmp_path / f"sessions{wide_m:+.0f}"
        base.mkdir()
        folder = hairpin._sebring_shape(base)
    finally:
        hairpin.WIDE_M = saved
    hairpin._clear()
    return folder


def _axis_drift(folder: Path) -> float:
    """How far apart the two laps' own axes name the apex, metres — the hairpin's disagreement."""
    from analysis import timeloss
    from analysis.mistakes import load_lap

    band = track_limits.band(folder)
    assert band is not None
    base = band.base(hairpin.APEX_M)
    assert base[0] is not None and base[1] is not None
    names: dict[int, float] = {}
    for number, path in dict(timeloss.lap_files(folder)).items():
        lap = load_lap(path, number)
        best, distance = float("inf"), None
        for value, x, z in zip(lap.d, lap.get("x_m"), lap.get("z_m")):
            if value is None or x is None or z is None:
                continue
            gap = math.hypot(float(x) - float(base[0]), float(z) - float(base[1]))
            if gap < best:
                best, distance = gap, float(value)
        assert distance is not None
        names[int(number)] = distance
    return max(names.values()) - min(names.values())


def _entry(folder: Path) -> dict:
    ideal = theory.theoretical_best(folder, folders=[folder])
    assert ideal is not None and ideal.complete
    draw = overlay.build_line(ideal, folder, folders=[folder])
    assert draw.entry is not None, draw.reason
    entry = draw.entry
    # the payload's own invariant, which a stepped distance axis must not break: one increasing axis
    # from 0 to the track's length. A join that moved a stretch backwards would fold the line here.
    assert entry["distance_m"][0] == 0.0
    assert entry["distance_m"][-1] == pytest.approx(entry["track_length_m"], abs=0.15)
    assert all(later > earlier
               for earlier, later in zip(entry["distance_m"], entry["distance_m"][1:]))
    return entry


# ------------------------------------------------------------------------------------------ the rule
def test_the_shipped_hairpin_fixture_draws_no_jump(tmp_path) -> None:
    """`WIDE_M=-12`, the shipped fixture: v0.3.27 drew 42.4 m at 824.9 -> 825.0 m. Now: none."""
    folder = _shape(tmp_path, -12.0)
    assert 18.0 <= _axis_drift(folder) <= 25.0, "the fixture is not the hairpin this test is about"
    entry = _entry(folder)
    assert jumps(entry["distance_m"], entry["x_m"], entry["z_m"]) == [], "the drawn line jumps"
    assert entry["joins"], "the ideal has no join on this fixture, so nothing about a join is tested"
    for join in entry["joins"]:
        assert join["meet_pair_m"] is not None, join
        assert join["meet_pair_m"] <= ideal_joins.MEET_MAX_M, (
            f"the join at {join['d']:.0f} m changes lap between two places "
            f"{join['meet_pair_m']} m apart")
        assert join["rule_met"] is True, join


def test_the_rig_s_44_to_54_m_hairpin_draws_no_jump(tmp_path) -> None:
    """`WIDE_M=-26`: the axes disagree by 49.7 m at the apex, the rig's Sebring number.

    On v0.3.27 this same fixture drew a **102.8 m** step at 997.4 -> 997.5 m — worse than the rig's
    43.6 m, exactly as the rig said the corner had got worse. After the position-based join there is
    no step at all, and every join is a place the two recordings put the car within the rig's 5 m.
    """
    folder = _shape(tmp_path, WIDE_RIG_M)
    drift = _axis_drift(folder)
    assert 44.0 <= drift <= 54.0, (
        f"the two laps' axes name the apex {drift:.1f} m apart, not the rig's 44-54 m")
    entry = _entry(folder)
    assert jumps(entry["distance_m"], entry["x_m"], entry["z_m"]) == [], "the drawn line jumps"
    assert entry["joins"], "the ideal has no join on this fixture, so nothing about a join is tested"
    for join in entry["joins"]:
        assert join["meet_pair_m"] is not None and join["meet_pair_m"] <= ideal_joins.MEET_MAX_M, join
        assert join["rule_met"] is True, join
    # the band numbers the rig said were already fine stay fine: this file must not have bought the
    # line at the band's expense
    assert entry["band_shift_m"] <= 0.25, entry["band_shift_m"]
    assert entry["band_wide"] == 0, entry["band_wide"]


# ------------------------------------------------------------------- the rule, without a drive on disk
class _Line:
    """One recorded line along +x, every metre of its own axis `shift` ahead of the other's.

    The smallest thing `core.ideal_joins` reads from a lap: `at("x_m", d)` and `at("z_m", d)`. Two of
    these with different `shift` are two laps whose distance axes disagree by `shift` while their
    positions are *identical* — the hairpin's parallel-legs case, in one dimension.
    """

    def __init__(self, shift: float):
        self.shift = float(shift)

    def at(self, channel: str, distance: float):
        if channel == "x_m":
            return float(distance) + self.shift
        if channel == "z_m":
            return 0.0
        return None


def _straight_band(reference: int = 1) -> track_limits.Band:
    """A straight band 3 m either side of x = d, sampled every 2 m — only so `switch()` has a frame."""
    grid = tuple(float(value) for value in range(0, 802, 2))
    return track_limits.Band(folder=Path("a straight"), reference=reference, grid=grid,
                             x_m=grid, z_m=tuple(0.0 for _ in grid),
                             heading=tuple(0.0 for _ in grid),
                             low=tuple(-3.0 for _ in grid), high=tuple(3.0 for _ in grid),
                             laps=(1,))


def test_a_meeting_the_payload_can_follow_steps_the_distance_axis_not_the_pen() -> None:
    """The incoming lap names the same place 42 m **later** on its own axis: draw it, jump-free.

    This is the rig's hairpin in one dimension. The two lines are the *same line* (lateral offsets
    equal at every station, which is why the v0.3.27 rule called it a crossing) but the incoming lap's
    distance for any place is 42 m further along; the join is therefore a pair of stations, 400 on the
    outgoing lap and 442 on the incoming one, with no step in x/z at all. The payload's `distance_m`
    steps 42 m there (`switch_after_m`), and that is the only place the disagreement is allowed to
    show: `distance_m` is one increasing axis, and 442 > 400 keeps it one.

    LOCAL FIX L86: a touching meeting is now a smooth spread (`from_closest`) instead of a step, and
    only its **sideways** gap is spread — here 0 m. The incoming lap is read at its own station for
    each place (`blend_shift_m`, 42 m), so the change of axis stays jump-free exactly as before.
    """
    before, after = _Line(0.0), _Line(-42.0)
    answer = ideal_joins.switch(400.0, before, after, bands=[_straight_band()])
    assert answer["kind"] == "blend" and answer["from_closest"] is True, answer
    assert answer["meet_pair_m"] == pytest.approx(0.0, abs=0.05), answer
    assert answer["residual_m"] == pytest.approx(0.0, abs=0.05), "only the sideways gap is spread"
    assert answer["d"] == pytest.approx(400.0, abs=0.5), answer
    assert answer["blend_shift_m"] == pytest.approx(42.0, abs=0.5), answer
    assert answer["rule_met"] is True and answer["rule_note"] is None, answer


def test_a_join_the_line_cannot_follow_is_refused_and_named_not_drawn_as_a_jump() -> None:
    """The same 42 m the **other** way: a meeting the one increasing axis cannot reach.

    Here the incoming lap names the place 42 m **earlier**, so the only jump-free join would start the
    incoming stretch at a station behind the outgoing one — the drawn line would fold back on itself,
    which the page's payload cannot have. v0.3.27 accepted this shape as a crossing (the lateral
    offsets agree) and drew the 42.4 m pen move the rig measured at Sebring; the answer now is a
    refusal with the numbers in it, and the spread (`blend`) is drawn with `rule_met: false`. The rig's
    words: *"If no pair within the limit exists, refuse the join (name it, `rule_met: false`) rather
    than draw a jump — a refusal is visible, a 43.6 m jump looks like a corner."*
    """
    before, after = _Line(0.0), _Line(42.0)
    answer = ideal_joins.switch(400.0, before, after, bands=[_straight_band()])
    assert answer["kind"] != "cross" or answer["meet_pair_m"] is None, answer
    assert answer["rule_met"] is False, answer
    assert answer["rule_note"], "a refused join must be named"
    assert "42.0 m" in answer["rule_note"], answer["rule_note"]
    # ... and it is not drawn as a step: a spread, or no join at all, never a 42 m chord
    assert answer["kind"] in ("blend", "none"), answer


def test_the_join_limit_sits_inside_the_rig_s_own_five_metres() -> None:
    """`MEET_MAX_M` is inside the rig's measure's second clause, so the two cannot drift apart.

    `rig-jumps-check.py`: a drawn step is a jump when it is over `3 × max(dd, 1 m)` **and** over 5 m.
    A join may therefore move the pen up to 5 m without the rig's own check calling it one; the limit
    here is 3 m — a few metres, inside that with margin, because a 5 m step is a lane change on a
    straight that the named spread draws better (`test_g48_hover.py`'s five-metre fixture). The faults
    this rules out are 42.4 m (the shipped fixture), 102.8 m (the widened one) and 43.6 m (the rig's
    Sebring).
    """
    assert 2.0 <= ideal_joins.MEET_MAX_M <= 5.0
    assert ideal_joins.MEET_WINDOW_M >= 55.0, (
        "the partner search must reach past the rig's 44-54 m hairpin disagreement")


def test_the_refusal_sentence_names_the_two_numbers_it_was_decided_from() -> None:
    """`meeting_note` says how far apart the lines are and how far the other axis puts the place.

    The limit it names is `JOIN_STEP_MAX_M` — the pen's sideways move, 0.3 m — and no longer
    `MEET_MAX_M` (3 m): v0.3.29 refuses a join unless the two recordings come within the step limit of
    each other, so a sentence quoting 3 m beside a 1.4 m gap would read as if the refusal were
    arbitrary. The 53.8 m case is the rig's Sebring refusal (`shift_gap_m` 53.8 at 2 886 m).
    """
    note = ideal_joins.meeting_note(2886.3, 53.8, 2832.5)
    assert "53.8 m" in note, note
    assert "53.8 m earlier" in note, note
    assert f"{ideal_joins.JOIN_STEP_MAX_M:.1f} m" in note, note
    assert "a join may step sideways" in note, note
    ahead = ideal_joins.meeting_note(100.0, 7.5, 112.0)
    assert "7.5 m" in ahead and "12.0 m further" in ahead, ahead
    assert "no position" in ideal_joins.meeting_note(100.0, None, None)
