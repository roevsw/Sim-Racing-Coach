"""The *method* behind `tests/RIG-SET.md` §9, checked on the tree it runs on.

§9's table is a measurement, not prose: 77 non-function fixtures, 186.2 s of setup, and the duplication
a second worker pays. Two rules produced it, and a rule that quietly stops matching the tree turns that
table into a story:

* **which fixtures count** — a fixture is recorded when its scope outlives one test (`module`,
  `session`, `package`) *and* it is written in `tests/`; pytest's own session fixtures are not this
  tree's to change and are not ours to charge;
* **which fixtures exist** — the rows come from an AST audit of `tests/`, so the count is the source's
  and not a list somebody maintained.

This file tests those two rules against the live tree — the fixture objects pytest itself has loaded in
this very run — and nothing else. The numbers stay in §9, where a person reads them; a test that pinned
seconds would fail on the rig for being a different machine, which is the opposite of the point.
"""

from __future__ import annotations

from pathlib import Path

import pytest

import fixture_costs

REPO = Path(__file__).resolve().parent.parent


@pytest.fixture()
def per_test():
    """A fixture of this file with the scope that does **not** count: built for one test, once."""
    return "per test"


def test_the_probe_counts_the_fixtures_the_audit_names(request, per_test) -> None:   # noqa: ARG001
    """The probe's rule, applied to the fixtures this run has loaded, finds exactly what the audit finds.

    `request` loads the session-scoped `state_root` from `tests/conftest.py`; `per_test` is this file's
    own per-test fixture. So one of each rule is live here: `state_root` must be counted (it is ours and
    its scope outlives a test), `per_test` must not be (a test runs once, whatever the distribution),
    and every fixture the rule accepts must be one the AST audit can name — otherwise the measurement
    would print a row for a fixture nobody can find, or miss one that every worker pays for.
    """
    manager = getattr(request.session, "_fixturemanager", None)
    loaded = getattr(manager, "_arg2fixturedefs", None)
    if not isinstance(loaded, dict):             # pytest renames a private; skip rather than assert a story
        pytest.skip("this pytest exposes no `_arg2fixturedefs`: the rule is checked by `--audit` alone")

    def name_of(fixturedef) -> tuple[str, str]:
        source = Path(fixturedef.func.__code__.co_filename).resolve()
        return source.relative_to(REPO).as_posix(), fixturedef.argname

    counted = {name_of(fixturedef)
               for entries in loaded.values() for fixturedef in entries
               if fixturedef.scope in fixture_costs.SCOPES and fixture_costs._ours(fixturedef)}
    audited = {(entry.file, entry.name) for entry in fixture_costs.discover()}

    assert counted, "the probe would record nothing in this run: `_ours` or the scope rule is broken"
    assert ("tests/conftest.py", "state_root") in counted, (
        f"the session fixture every run builds is not counted by the probe's own rule: {sorted(counted)}")
    assert not any(name == "per_test" for _, name in counted), (
        "a per-test fixture is being counted: it would be charged to a worker for a build it cannot repeat")
    assert counted <= audited, (
        f"the probe would record fixtures the AST audit does not name: {sorted(counted - audited)} — "
        f"run `python tests/fixture_costs.py --audit` and add what it prints to §9")
    assert (REPO / "tests" / "conftest.py").is_file() and any(
        entry.scope == "session" for entry in fixture_costs.discover()), (
        "the audit no longer sees the one session-scoped fixture §9 says is the only one")
