"""Lap splitting as a pure function (CONTRACT.md §6).

The game's lap counter is primary when the source provides one; a lap-distance wrap is the fallback.
The function is deliberately free of I/O so it can be tested on a list of rows.
"""

from __future__ import annotations

from typing import Protocol, Sequence

from core.contract import LapBoundary
from laps.classify import lap_validity


class RowLike(Protocol):
    def __getitem__(self, key: str) -> object: ...


OUT_LAP_START_M = 50.0      # starting further than this from the line means the recording began mid-lap
COMPLETE_FRACTION = 0.95    # a final lap shorter than this fraction of the track did not complete


MIN_WRAP_FROM_M = 200.0     # a "crossing" from 30 m to 10 m is noise, not a lap
WRAP_FRACTION = 0.5         # the distance must more than halve
NEAR_END_FRACTION = 0.98    # ...and it must have been at the far end of the lap we have seen

#: A forward jump this large between two samples is not a position reading. Measured on the two
#: 2026-11-29 Nordschleife drives, the largest forward step of `lap_dist_m` between two consecutive
#: rows is **97.0 m** (crash drive) and 95.3 m (1134 drive) — a 1.2 s dropout at 290 km/h. At
#: 300 km/h this bound is 12 s of driving. It exists because a source that repeats a stale frame
#: after the crossing writes the *pre*-crossing distance again (25 389 m after 0.0 m), and that row
#: must not be read as "the car is near the end of the lap again".
MAX_FORWARD_JUMP_M = 1000.0
#: A counter that decreases *and* a distance that jumps back by this much is a restart (F3). The
#: 11:34 drive jumps 872.078 -> 297.601 m (574 m); a lap crossing never moves backwards by half a lap
#: without the counter rising, and that case is handled by the wrap test above.
RESTART_JUMP_M = 400.0

PAUSE_SPEED_RATIO = 0.35    # distance covered per second, against the speed reported across the gap
PAUSE_MIN_GAP_S = 0.25      # shorter than this a pause cannot be told from a slow corner

#: A boundary that would leave a lap shorter than this is not honoured, and the rows stay in the lap
#: they came from (F3). A restart one sample after a start/finish crossing would otherwise invent a
#: 0.02 s lap; "no lap under 1 s" is the driver's acceptance for the restart cut, and the same floor
#: keeps a repeated stale crossing row from splitting a 0.04 s lap out of the stream.
MIN_LAP_S = 1.0


class CrossingRule:
    """The start/finish crossing, from the signals AMS2 actually gives — and **without a track length**.

    Measured on the rig: AMS2 keeps `mCurrentLap` and `mLapsCompleted` unchanged at the first crossing
    after leaving the pit, and a session that opened while the game was paused stored
    `track_length_m = 0.0`, so a rule that needs the length silently never splits. This one needs only
    the row before and the largest distance seen so far.
    """

    WRAP_AFTER_COUNTER_ROWS = 3   # the counter and the wrap can land a row apart; one crossing

    def __init__(self) -> None:
        self._prev_lap: int | None = None
        self._prev_dist: float | None = None
        # the furthest point of the lap being driven *now*, reset at every boundary. A session-wide
        # maximum cannot answer "is the car at the end of this lap": after a crossing to 2 m, every
        # later distance is "near the end" of the previous lap, which is how a duplicated crossing
        # row splits a 0.04 s lap out of the stream.
        self._lap_max = 0.0
        self._rows = 0
        self._suppress_wrap_until = -1
        # the length the session's own crossings measure, 0.0 until one has been seen: this is the
        # only length a recording contains, and §6's "did the last lap complete?" test needs one
        self.observed_length_m = 0.0

    def feed(self, lap: object, dist: object) -> bool:
        lap_i = _int_or_none(lap)
        dist_f = _float_or_none(dist)
        crossed = False
        self._rows += 1

        # a forward step larger than a car can drive between two samples is not a position reading
        # (a source that repeats a stale frame writes the previous lap's distance again). Such a row
        # may not move `_prev_dist` and may not become the lap's furthest point.
        # ...but only a step that lands at the far end of a lap the session has already measured:
        # a stale frame repeats the previous lap's near-line distance. A sparse stream (a replay, a
        # hand-written test, rows 200 s apart) legitimately jumps kilometres per row, and before the
        # first crossing there is no length to judge against.
        if (dist_f is not None and self._prev_dist is not None
                and dist_f - self._prev_dist > MAX_FORWARD_JUMP_M
                and self.observed_length_m > 0
                and dist_f >= NEAR_END_FRACTION * self.observed_length_m):
            dist_f = None

        if lap_i is not None and self._prev_lap is not None:
            if lap_i > self._prev_lap:
                # The counter is the primary signal, but an increment that lands two rows after the
                # distance already wrapped is the same crossing seen twice — the 0.02-0.04 s phantom
                # lap — and an increment a third of the way round is a renumbering glitch. Both are
                # refused by asking what the wrap asks: has the lap that ends here been driven?
                crossed = self._lap_has_been_driven()
                if crossed:
                    self._suppress_wrap_until = self._rows + self.WRAP_AFTER_COUNTER_ROWS
            elif lap_i < self._prev_lap:
                # A restart renumbers the session. Rig fix F3 (driver's decision 2026-11-29): cut at
                # it — the time before a restart does not count in the lap that follows. The cut
                # needs the distance to have jumped *back* as well (the 11:34 drive: counter 3 -> 1
                # with 872.078 -> 297.601 m); a counter reset on its own is a renumbering glitch and
                # stays suppressed, which is what this branch has always done for that case.
                if (dist_f is not None and self._prev_dist is not None
                        and self._prev_dist - dist_f > RESTART_JUMP_M):
                    crossed = True
                    self._suppress_wrap_until = self._rows + self.WRAP_AFTER_COUNTER_ROWS
                else:
                    self._prev_lap, self._prev_dist = lap_i, dist_f
                    if dist_f is not None:
                        self._lap_max = dist_f
                    return False

        if (not crossed and self._rows > self._suppress_wrap_until
                and dist_f is not None and self._prev_dist is not None):
            crossed = (
                self._prev_dist >= MIN_WRAP_FROM_M
                and dist_f < WRAP_FRACTION * self._prev_dist
                and self._prev_dist >= NEAR_END_FRACTION * self._lap_max
            )

        if crossed and self._prev_dist is not None:
            # the furthest the car reached before the line is one lap: a crossing is the only
            # measurement of a lap length that the recording itself carries
            self.observed_length_m = max(self.observed_length_m, self._prev_dist)

        self._prev_lap = lap_i if lap_i is not None else self._prev_lap
        if dist_f is not None:
            self._prev_dist = dist_f
            self._lap_max = max(self._lap_max, dist_f)
        if crossed:
            # a boundary starts a new lap, so from here the furthest point *of that lap* counts
            self._lap_max = self._prev_dist if self._prev_dist is not None else 0.0
        return crossed

    def _lap_has_been_driven(self) -> bool:
        """Is a crossing at this row believable, from the distance alone?

        Two rows after a crossing the car has covered metres; a lap that ends has covered a lap.
        The floor is this module's own noise floor for a wrap (`MIN_WRAP_FROM_M`: "a crossing from
        30 m to 10 m is noise, not a lap"), and once the session has measured a lap the counter must
        also arrive after at least `WRAP_FRACTION` of it — the same fraction the wrap test uses for
        "the distance halved". Deliberately *not* `NEAR_END_FRACTION`: a reset, a teleport to the
        pit box or a shortcut can leave a real lap shorter than the previous one, and that lap must
        still close.
        """
        if self._lap_max <= 0.0:
            # no distance has arrived in this lap at all: the counter is the only evidence there is
            return True
        if self._lap_max < MIN_WRAP_FROM_M:
            return False
        if self.observed_length_m > 0 and self._lap_max < WRAP_FRACTION * self.observed_length_m:
            return False
        return True


def split_laps(
    rows: Sequence[RowLike],
    track_length_m: float,
    *,
    min_rows: int = 2,
) -> list[LapBoundary]:
    """Split recorded rows into laps.

    `rows` are raw.csv.gz style rows: they carry `t_s`, `lap`, `lap_dist_m` and `lap_valid`.
    `track_length_m` is only used to label an incomplete final lap — the boundary itself comes from
    `CrossingRule`, which needs no length (a session that opened while the game was paused stores 0.0).
    """
    if not rows:
        return []

    boundaries: list[LapBoundary] = []
    start = 0
    rule = CrossingRule()
    # LOCAL FIX L48 (rig 2026-12-10): the two cells the rule reads from every row, as two lists.
    # For rows that are columns already (`laps.read.ColumnRows`) no row is made to read them: the
    # splitter asked 2.5 million cells of one 20-lap drive through a row object each.
    cell = _cell_reader(rows)
    rule.feed(cell("lap", 0), cell("lap_dist_m", 0))

    for index in range(1, len(rows)):
        if rule.feed(cell("lap", index), cell("lap_dist_m", index)):
            if not _long_enough(rows, start, index - 1, min_rows):
                # a cut this close to the previous one would leave a lap of a few samples: no lap
                # under MIN_LAP_S is invented, and no row is lost with it — the segment simply
                # continues, which is what a repeated crossing row looks like from the rows alone
                continue
            length = _length_for_type(track_length_m, rule.observed_length_m)
            _append(boundaries, rows, start, index - 1, length, min_rows)
            start = index

    length = _length_for_type(track_length_m, rule.observed_length_m)
    _append(boundaries, rows, start, len(rows) - 1, length, min_rows, final=True)
    for position, boundary in enumerate(boundaries, start=1):
        boundary.number = position
    return boundaries


def classify(
    rows: Sequence[RowLike],
    track_length_m: float,
    *,
    is_first: bool,
    is_final: bool,
) -> tuple[str, bool, float]:
    """Lap type, validity and duration for one lap's rows (CONTRACT.md §6)."""
    first, last = rows[0], rows[-1]
    t0 = _float_or_none(first.get("t_s")) or 0.0
    t1 = _float_or_none(last.get("t_s")) or t0
    start_dist = _float_or_none(first.get("lap_dist_m")) or 0.0
    end_dist = _float_or_none(last.get("lap_dist_m")) or 0.0

    if is_final and (track_length_m <= 0 or end_dist < COMPLETE_FRACTION * track_length_m):
        # the recording stopped before the line: this lap did not complete. An unknown length counts
        # as incomplete — a completed lap ends at a crossing, and a crossing measures the length
        lap_type = "in"
    elif is_first:
        lap_type = "out" if start_dist > OUT_LAP_START_M else "timed"
    else:
        lap_type = "timed"

    # F4: the lap's first row is the start/finish crossing row and still carries the previous
    # lap's verdict, so the lap is read from the rows after it (see `classify.lap_validity`)
    valid = lap_validity(_cells(rows, "lap_valid")).valid is not False
    # the length matters here: a gap that straddles the start/finish line has a negative `covered`
    # and is not a reversal (F6 — this call used to take the default 0.0 and skip that branch)
    paused = paused_seconds(rows, track_length_m=track_length_m)
    return lap_type, valid, round(max(0.0, t1 - t0 - paused), 6)


def _cells(rows: Sequence[RowLike], name: str) -> list:
    """`[row.get(name) for row in rows]` — from the columns when the rows are columns (L48)."""
    cells = getattr(rows, "cells", None)
    if cells is not None:
        return cells(name)
    return [row.get(name) for row in rows]


def _cell_reader(rows: Sequence[RowLike]):
    """`cell(name, index)` = `rows[index].get(name)`.

    LOCAL FIX L48: one rule body for both shapes of rows. Rows that are columns hand each asked
    column over once, as a list, and a cell is an index into it; any other rows are read row by row
    exactly as before, a cell at a time and only when the rule asks for it.
    """
    cells = getattr(rows, "cells", None)
    if cells is None:
        return lambda name, index: rows[index].get(name)
    held: dict[str, list] = {}

    def cell(name: str, index: int):
        column = held.get(name)
        if column is None:
            column = held[name] = cells(name)
        return column[index]

    return cell


def _long_enough(rows: Sequence[RowLike], start: int, end: int, min_rows: int) -> bool:
    """Is the segment `rows[start..end]` a lap worth cutting out — at least `MIN_LAP_S` long?

    Rows, and time when the rows carry it: a recording with no `t_s` in these rows cannot be timed,
    and then `min_rows` is all the evidence there is (§13 D1 — a missing channel is not a zero).
    """
    if end - start + 1 < min_rows:
        return False
    first = _float_or_none(rows[start].get("t_s"))
    last = _float_or_none(rows[end].get("t_s"))
    if first is None or last is None:
        return True
    return last - first >= MIN_LAP_S


def _append(
    boundaries: list[LapBoundary],
    rows: Sequence[RowLike],
    start: int,
    end: int,
    track_length_m: float,
    min_rows: int,
    *,
    final: bool = False,
) -> None:
    if end - start + 1 < min_rows:
        return
    lap_type, valid, time_s = classify(
        rows[start : end + 1], track_length_m, is_first=not boundaries, is_final=final
    )
    boundaries.append(
        LapBoundary(
            number=0,
            start_idx=start,
            end_idx=end,
            time_s=time_s,
            type=lap_type,
            valid=valid,
            sector_times_s=[],
        )
    )


def _float_or_none(value: object) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def _int_or_none(value: object) -> int | None:
    number = _float_or_none(value)
    return None if number is None else int(number)


def _length_for_type(track_length_m: float, observed_length_m: float) -> float:
    """The length the "did this lap complete?" test may use: what the game said, else what this
    recording's own crossings measured, else 0.0 — which `classify` reads as "unknown, not complete".

    The furthest distance *seen so far* is not a substitute. Measured on the 2026-11-29 Nordschleife
    folder (a session that opened while the game was paused, so `track_length_m` stayed 0.0 after 25
    minutes): killed at 40 % of its first lap, the recording's furthest distance is 0.40 L, and
    0.40 L >= 0.95 x 0.40 L called the fragment a completed timed lap.
    """
    if track_length_m and track_length_m > 0:
        return float(track_length_m)
    return float(observed_length_m)


def paused_seconds(rows: Sequence[RowLike], *, track_length_m: float = 0.0) -> float:
    """Seconds inside these rows when `t_s` advanced and the car did not move (a pause).

    The recorder cannot see the game's paused flag — §4 A2 stops emitting while the game is paused, so
    a pause leaves a jump in `t_s` and nothing else — but the rows still carry both the elapsed time
    and the distance actually covered. Across a pause the car stands still while the reported speed
    keeps its last value; across a dropout (frames the app never saw) the covered distance matches the
    speed times the elapsed time. The ratio, not the gap length, is therefore the test.

    Measured on the 2026-11-29 Nordschleife recording: of the 47 gaps over 0.5 s, 43 have a ratio of
    0.91..1.23 (dropouts, real driving time), one — 16.525 s at 66.9 km/h covering 2.5 m — has 0.008,
    and two have no usable ratio. A channel a row does not carry is never a pause (§13 D1).
    """
    total = 0.0
    cell = _cell_reader(rows)                  # LOCAL FIX L48: the same cells, row `index` and the next
    for index in range(len(rows) - 1):
        t0 = _float_or_none(cell("t_s", index))
        t1 = _float_or_none(cell("t_s", index + 1))
        if t0 is None or t1 is None:
            continue
        elapsed = t1 - t0
        if elapsed < PAUSE_MIN_GAP_S:
            continue
        # §16 N2 evidence, when the row carries it: between two rows, every frame that was read and
        # dropped as paused is counted here, so a positive count *is* the game's own statement that
        # this gap was paused — including the pause a standing car cannot show through a ratio
        # (`paused_frames` is a count of frames, not seconds; the whole gap is subtracted, which
        # over-counts only by any frames lost in the same interval)
        paused_frames = _int_or_none(cell("paused_frames", index + 1))
        if paused_frames is not None and paused_frames > 0:
            total += elapsed
            continue
        if str(cell("game_state", index + 1) or "") == "3":
            # a recording made before v0.1.19 still holds paused rows: the game's own state wins
            total += elapsed
            continue
        d0 = _float_or_none(cell("lap_dist_m", index))
        d1 = _float_or_none(cell("lap_dist_m", index + 1))
        v0 = _float_or_none(cell("speed_kmh", index))
        v1 = _float_or_none(cell("speed_kmh", index + 1))
        if d0 is None or d1 is None or v0 is None or v1 is None:
            continue
        covered = d1 - d0
        if covered < 0.0:
            if track_length_m > 0 and covered + track_length_m > 0:
                covered += track_length_m      # the pair straddles the start/finish line
            else:
                continue                       # reversing: a paused car does not go backwards
        speed = min(v0, v1) / 3.6              # m/s; the slower end is the conservative choice
        if speed <= 1.0:
            continue    # stationary at one end: a pause and a car sitting still look identical
        if covered / elapsed < PAUSE_SPEED_RATIO * speed:
            total += elapsed
    return round(total, 6)
