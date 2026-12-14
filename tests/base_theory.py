"""v0.3.22's `theoretical_best`, frozen — the answer the stored ideal lap has to equal.

This is `analysis/theory.py`'s function at commit a50cb78, with one deliberate change: the G48
evidence is measured **from the lap rows** (`drivable._measure_lap`, the pre-facts reader) rather than
through `drivable.evidence`, so the comparison in `test_k1_ideal.py` is between two whole chains and
not only between two arithmetic paths:

    v0.3.22:  lap file rows -> 9 columns -> find_excursions / Evidence -> cells -> chain
    v0.3.23:  lap file rows -> laps.facts (once) -> stored cells       -> chain

Everything else — the qualifying rule, `laps.pb`'s corpus, the sector bounds, the outlier and
plausibility guards, the drivable chain and the trust sentence — is the shipped code, which the new
`theoretical_best` still calls (`analysis.theory`'s own helpers). The one edit is that a candidate
cell is a `theory._Cell` instead of a plain tuple, because the shipped chain compares cells by name.

It is a test's reference implementation, not a second answer the app may use: nothing outside the
tests imports it.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Sequence

from analysis import drivable
from analysis.theory import (_Cell, _Choice, _Layer, _best_lap_s, _ceil_ms, _chain, _corpus,
                             _one_drive, _plausible, _same_slot, _trusted, OUTLIER_RATIO, PARTIAL_M,
                             SectorBest, TheoreticalBest)
from laps import pb as laps_pb


def rows_evidence(folder: Path) -> drivable.Evidence | None:
    """One folder's evidence measured from its lap **files** — `drivable._measure` before the facts."""
    excursions: dict[int, tuple[tuple[float, float], ...]] = {}
    axis: dict[int, tuple[Any, ...]] = {}
    # the lap **files the app uses**, not the text ones: a drive `ingest.convert` converted has
    # `lap_NNN.colz` and no CSV at all, and the rig's drives are converted (v0.3.27, the rig's 72
    # Windows failures). `laps.columns.lap_files` is the one rule for "the file a lap is";
    # `_measure_lap` reads either shape through `series._lap_columns`.
    from laps import columns as lap_columns

    for path in lap_columns.lap_files(folder):
        digits = "".join(char for char in path.stem if char.isdigit())
        if not digits:
            continue
        number = int(digits)
        measured = drivable._measure_lap(path, number)
        if measured is None:
            continue
        excursions[number], axis[number] = measured
    if not excursions:
        return None
    return drivable.Evidence(folder=Path(folder), excursions=excursions, axis=axis)


def base_theoretical_best(folder: str | Path, *, conditions: str = "same",
                          folders: Sequence[Path] | None = None) -> TheoreticalBest | None:
    """The ideal lap of `folder`'s car, track and layout — the best micro-sectors, added up.

    `conditions="same"` (the default) builds it only from laps in the condition keys the drive itself
    was driven in; `"any"` widens the pool to every comparable lap and the answer then says
    `same_conditions=False` when a sector came from another key. Both pools are `laps.pb`'s rules
    (`identity`, `qualifying`, `condition_key`), so a lap this function may use is exactly a lap
    `laps.pb.personal_best` could have chosen.

    Returns None when there is nothing to add up: no qualifying lap in scope, no readable sector
    grid, or no sector measured in any lap.
    """
    folder = Path(folder)
    book = laps_pb._corpus(folders)
    answers: dict[str, dict[str, Any]] = {str(f): (book.answer(f) or {}) for f in book.folders}
    mine = answers.get(str(folder)) or {}
    if not mine:
        return None
    keys = laps_pb.identity(mine)
    if not all(keys):
        return None
    my_conditions = {laps_pb.condition_key(row.get("conditions"))
                     for row in laps_pb.qualifying(mine)}
    if conditions != "any" and not my_conditions:
        return None                      # no lap of this drive may be compared: nothing to build on

    corpus = _corpus(book.folders)
    shape = corpus.grid(folder) if folder in book.folders else None

    # every drive that may contribute, one copy each, in a stable order
    pool: list[tuple[Path, dict[int, dict[str, Any]], _Grid]] = []
    for other in book.folders:
        answer = answers.get(str(other)) or {}
        if not answer or laps_pb.identity(answer) != keys:
            continue
        if _one_drive(other, answer, book.folders, answers) != other:
            continue                     # the other window of this drive stands for it
        grid = corpus.grid(other)
        if grid is None:
            continue
        qualified = {int(row.get("number") or 0): row for row in laps_pb.qualifying(answer)}
        if not qualified:
            continue
        pool.append((other, qualified, grid))
        if shape is None:
            shape = grid
    if shape is None:
        return None

    total = shape.sectors
    # Every cell that may fill a slot, per slot: the best of them is the sector, and *how many*
    # there are is half the answer (a sector measured once is not a best of anything).
    cells: dict[int, list[tuple[float, str, int, str, str, bool]]] = {}
    suspect: set[int] = set()
    laps_seen: set[tuple[str, int]] = set()
    drives_seen: set[str] = set()
    for other, qualified, grid in pool:
        answer = answers.get(str(other)) or {}
        session_id = str(answer.get("session_id") or other.name)
        source = str(answer.get("source") or "")
        for number, row in qualified.items():
            key = laps_pb.condition_key(row.get("conditions"))
            # the foundation's own rule, not a second one: `unknown` never excludes a lap
            if conditions != "any" and not laps_pb.conditions_agree(key, my_conditions):
                continue
            in_conditions = key in my_conditions
            measured = False
            for index in range(min(total, grid.sectors)):
                # the slot is the asked drive's sector, and only a cell over the same tarmac —
                # measured whole — may fill it
                if not _same_slot(shape.bounds[index], grid.bounds[index]):
                    continue
                value = grid.usable(number, index)
                if value is None:
                    continue
                if not _plausible(value, grid.measured(number, index)):
                    suspect.add(index + 1)     # a recording that jumped: not a sector
                    continue
                measured = True
                cells.setdefault(index, []).append(
                    _Cell(time_s=value, folder=str(other), lap=int(number), session_id=session_id,
                          source=source, same_conditions=in_conditions))
            if measured:
                laps_seen.add((str(other), number))
                drives_seen.add(str(other))
    if not cells:
        return None

    best: dict[int, SectorBest] = {}
    thin: list[int] = []
    seen: dict[str, drivable.Evidence | None] = {}

    def evidence_of(name: str) -> drivable.Evidence | None:
        if name not in seen:
            seen[name] = rows_evidence(Path(name))
        return seen[name]

    # G48: per sector, which cells can be driven as part of this lap. Rule (a) — the lap stayed on
    # the road in the sector and in the run-in past it — is asked here, once per cell; rule (b), the
    # join, needs two neighbours and is asked by `_chain` below.
    layers: list[_Layer] = []
    # J4 (v0.3.22): one ask reads the evidence of every drive it may add up, and that number is
    # the question's, not the cache's — 7 drives on the rig's Nordschleife against a cache that held
    # 6 folders, so every ask evicted a folder it was still working through and the next ask read
    # all seven again. `hold` keeps this ask's folders until it is done (`drivable.hold`), and the
    # budget (`drivable.CACHE_BYTES`) is what bounds the memory afterwards.
    with drivable.hold():
        for index in sorted(cells):
            ranked = sorted(cells[index])
            if len(ranked) == 1:
                thin.append(index + 1)             # one measurement: a best of nothing
            dropped = False
            while len(ranked) >= 2 and ranked[0][0] * OUTLIER_RATIO < ranked[1][0]:
                # quicker than half the next-best lap needed for the same 200 m: a fault, not a sector
                ranked.pop(0)
                dropped = True
            if dropped:
                suspect.add(index + 1)
            if not ranked:
                continue
            low, high = shape.bounds[index]
            layer = _Layer(sector=index + 1, quickest=ranked[0])
            for place, candidate in enumerate(ranked):
                value, name = candidate.time_s, candidate.folder
                number, session_id = candidate.lap, candidate.session_id
                source, in_conditions = candidate.source, candidate.same_conditions
                here = evidence_of(name)
                if here is not None:
                    road = here.left_road(number, low, high)
                    if not road.ok:
                        if place == 0:
                            layer.why_quickest = road.why
                        continue
                choice = _Choice(cell=candidate,
                                 entry=None if here is None else here.state(number, low),
                                 exit=None if here is None else here.state(number, high))
                layer.choices.append(choice)
                if place == 0:
                    layer.quickest_choice = choice
            layers.append(layer)

    picked, refused, forced = _chain(layers)
    for sector in sorted(picked):
        cell = picked[sector]
        value, name, number = cell.time_s, cell.folder, cell.lap
        session_id, source, in_conditions = cell.session_id, cell.source, cell.same_conditions
        best[sector - 1] = SectorBest(
            sector=sector, from_m=shape.bounds[sector - 1][0], to_m=shape.bounds[sector - 1][1],
            time_s=value, session_id=session_id, lap=number, folder=Path(name),
            source=source, same_conditions=in_conditions)
    if not best:
        return None

    sectors = tuple(best[index] for index in sorted(best))
    missing = tuple(index + 1 for index in range(total) if index not in best)
    time_s = _ceil_ms(sum(sector.time_s for sector in sectors))
    best_real = laps_pb.personal_best(folder, conditions=conditions, folders=book.folders)
    best_real_s = None if best_real is None else best_real.time_s
    trusted, because = _trusted(time_s, len(sectors), total, thin, best_real_s)
    return TheoreticalBest(
        folder=folder, conditions=conditions, time_s=time_s,
        sector_m=shape.sector_m, sectors=sectors, sectors_total=total, missing=missing,
        thin=tuple(thin), suspect=tuple(suspect), trusted=trusted, untrusted_because=because,
        refused=tuple(refused), forced=tuple(forced),
        laps_considered=len(laps_seen), drives_considered=len(drives_seen),
        same_conditions=all(sector.same_conditions for sector in sectors),
        best_real_s=best_real_s, best_real=best_real)
