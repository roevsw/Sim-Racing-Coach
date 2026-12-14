"""Where the app keeps its own state between runs — one root, and a test run's own root.

The rig's finding (v0.3.30 step 9, `2026-12-07_v0.3.30_rig-check.md`): *"during pytest
`D:\\sim-coach\\.cache\\warm\\page.json` held pytest's own pid (21448)"*, with a real drive's folder in
it, and *"five old drive folders' change time became 03:53 though no file inside them changed"*.
A page render writes its mark, each lap's facts, the measured grids, the stored ideal, the verdict
store and the drawn line, and every one of those modules said `<this file>/../.cache/<name>` — the
**install's** own folder. A test that renders a page therefore writes into the app's own `.cache`,
and a test that reads a lap of a drive recorded before G55 writes `lap_NNN.colz` beside the driver's
own text lap (`laps.columns`), which is how a **drive folder's** change time moves while no file in
it changes: the store is rebuilt with the bytes it already had.

Measured here (the 31 test modules that use a real drive and call a writer, audit-hooked): 4 578
writes into `.cache/facts`, 603 into `.cache/verdicts`, 450 into `.cache/warm`, 132 into
`.cache/ideal`, 12 into `.cache/ideal-chunk`, and a `.colz` store rebuilt in
`.scratch/rig/2026-11-29_1134_…/laps/` by ten tests. `tests/test_isolation.py` is the guard that
this can never happen again silently.

So there is one root, here: the project root, or the folder `SIMCOACH_STATE_ROOT` names. Every
module that keeps something between runs asks this module for it, and `tests/conftest.py` sets the
variable once for the whole session. Three reasons it is an environment variable and not only the
setters the tree already has (`core.warm.set_claim_directory`, `analysis.theory.set_store_directory`,
`laps.facts.set_directory`, `core.verdicts.set_directory`, `core.serve.set_ideal_chunk_directory`):

* **a child process reads it too.** `core.warm.spawn_worker` starts `python -m core.warm_worker`,
  which writes facts, grids, the kept chunk and the claim of its own. A module global a test sets is
  not in that process; an inherited environment variable is. One sweep writing the install's
  `.cache` during a test run is the same defect one process further out.
* **a test that restores a setter cannot put the install back in reach.** `set_store_directory(None)`
  in a `finally` is how most of the suite cleans up; with the root named by the environment, `None`
  means "the default", and the default of a test run is that run's temporary folder.
* **one rule for every store**, so the guard can state one property for all of them instead of
  seven, and a store added tomorrow has one place to ask.

A driver never sets it: with the variable absent, every default is exactly the path it always was.
The value should be absolute; a relative one is taken relative to the process's working directory,
which is not something a test run should rely on.
"""

from __future__ import annotations

import os
from pathlib import Path

#: Names the folder a test run keeps every store in. Absent = the project root (the app).
STATE_ROOT_SETTING = "SIMCOACH_STATE_ROOT"


def project_root() -> Path:
    """The folder `core/` lives in — the install, or the app folder a test run is reading."""
    return Path(__file__).resolve().parent.parent


def state_root() -> Path:
    """Where the app keeps what it keeps between runs: the project root, or the test run's own."""
    named = os.environ.get(STATE_ROOT_SETTING, "").strip()
    return Path(named) if named else project_root()


def cache_directory(name: str) -> Path:
    """One store under `<root>/.cache`: `warm`, `facts`, `theory`, `ideal`, `verdicts`, `ideal-chunk`.

    The name is the folder's own name, not a category invented here — each module's docstring
    already says what its folder holds and why it is a cache (nothing in it cannot be worked out
    again, and a read-only install answers slowly and correctly).
    """
    return state_root() / ".cache" / name
