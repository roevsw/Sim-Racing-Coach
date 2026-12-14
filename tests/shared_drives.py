"""The real drives' answers: built once a **session**, not once a module.

`tests/RIG-SET.md` §9 counted the fixtures a worker rebuilds — 15 of them build an answer from a real
drive, for 97.3 s of setup — and named the fault inside that number: six modules ask the same two
2026-11-29 drives for the same answer. The 16:03 crash drive's report is built three times
(`test_what_happened.py`, `test_lap_typing.py`, `test_g8.py`), the 11:34 clean drive's report twice
(`test_page.py`, `test_g33_pbcompare.py`), and each drive's lap verdicts twice (`test_lap_typing.py`,
`test_g8.py`). A `scope="module"` fixture is built once per **module**, so the second module pays the
same seconds again for an answer that cannot have changed: `tests/conftest.py`'s guard forbids writing
into a drive folder, so between two modules the folder is the same bytes and the report is the same
report.

`Pool` is the whole rule that makes those one build: key a build on the folder's **real path**, keep
the object, and hand the first answer to the next asker. `tests/conftest.py` gives it two
session-scoped fixtures — `shared_report` and `shared_verdicts` — and each module's own fixture keeps
its own skip condition and asks one of them instead of building. Two constants that name the same
drive (`test_page.RIG` and `test_g33_pbcompare.DRIVE_1134` are both
`drive("2026-11-29_1134_…")`) are one key after `resolve()`, which is why the pool is keyed on the
path and not on the name a module gave it.

What this is **not**:

* not a cache. Nothing is written, nothing outlives the process, and no folder is keyed on a file's
  save time. A folder nothing has asked for yet still pays its own build; the pool is the object an
  earlier module already had, held for the session instead of dropped at the module's end.
* not a copy. The object is **shared**: a test that mutated the report it was handed would change the
  answer a later module reads. None of the six modules does (they read `report["laps"]`,
  `report["per_lap"]`, … and build their own reports for the folders they change), and
  `tests/test_shared_drives.py` is what keeps the tree that way — the same test fails if a module
  goes back to building its own copy.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable


class Pool:
    """One build per folder per process: ask twice, get the first answer twice."""

    def __init__(self, build: Callable[[Path], Any], what: str) -> None:
        #: The builder — `analysis.report.build_report` or `laps.read.classify_folder`.
        self.build = build
        #: What is being pooled, for a failure message: "report", "verdicts".
        self.what = what
        self._answers: dict[str, Any] = {}
        #: How many times `build` actually ran. A test pins it; the measurement in `tests/RIG-SET.md`
        #: §9 counts seconds, and this counts the thing the seconds are for.
        self.builds = 0

    def __call__(self, folder: Path | str) -> Any:
        """The answer for `folder`: the first one built in this process, or a build now.

        Keyed on the **resolved** path so that two modules' constants naming the same drive are one
        entry, and `Path(folder)` is what the builder is handed — the callers pass a `Path` anyway,
        and a fixture that passed a string would otherwise build twice.
        """
        key = str(Path(folder).resolve())
        if key not in self._answers:
            self.builds += 1
            self._answers[key] = self.build(Path(folder))
        return self._answers[key]

    def __len__(self) -> int:
        """How many folders this pool holds — one entry per drive, not per asker."""
        return len(self._answers)

    def __contains__(self, folder: object) -> bool:
        return str(Path(str(folder)).resolve()) in self._answers
