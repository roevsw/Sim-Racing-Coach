"""The contract is the one thing every module depends on, so it gets its own tests."""

from __future__ import annotations

import itertools

import pytest

from core import contract as C


def test_the_base_column_set_is_frozen_at_42() -> None:
    assert len(C.BASE_COLUMNS) == 42
    assert len(set(C.CANONICAL_COLUMNS)) == len(C.CANONICAL_COLUMNS)
    assert C.CANONICAL_COLUMNS[:42] == C.BASE_COLUMNS
    assert C.CANONICAL_COLUMNS[42:] == C.CONDITION_COLUMNS


def test_raw_columns_insert_lap_second() -> None:
    assert C.RAW_COLUMNS[:2] == ("t_s", "lap")
    assert C.RAW_COLUMNS[0] == C.CANONICAL_COLUMNS[0]
    assert C.RAW_COLUMNS[2:] == C.CANONICAL_COLUMNS[1:]
    C.check_columns(C.RAW_COLUMNS, raw=True)


def test_every_channel_group_is_canonical() -> None:
    for group, names in C.CHANNEL_GROUPS.items():
        for name in names:
            assert name in C.CANONICAL_COLUMNS, (group, name)


def test_required_channels_are_canonical() -> None:
    assert C.REQUIRED_CHANNELS <= set(C.CANONICAL_COLUMNS)


def test_check_columns_accepts_the_canonical_order() -> None:
    C.check_columns(C.CANONICAL_COLUMNS)


def test_check_columns_rejects_reordering() -> None:
    swapped = list(C.CANONICAL_COLUMNS)
    swapped[1], swapped[2] = swapped[2], swapped[1]
    with pytest.raises(ValueError, match="out of order"):
        C.check_columns(swapped)


def test_check_columns_rejects_extra_and_missing() -> None:
    with pytest.raises(ValueError, match="column set differs"):
        C.check_columns([*C.CANONICAL_COLUMNS, "new_thing"])
    with pytest.raises(ValueError, match="column set differs"):
        C.check_columns(C.CANONICAL_COLUMNS[:-1])


def test_frame_rejects_non_canonical_channel() -> None:
    with pytest.raises(ValueError, match="not canonical"):
        C.Frame(t_s=0.0, values={"speed": 1.0})


def test_frame_row_follows_raw_order_and_keeps_missing_empty() -> None:
    f = C.Frame(t_s=1.5, values={"speed_kmh": 100.0, "gear": 4}, lap=2)
    row = f.row()
    assert list(row) == list(C.RAW_COLUMNS)
    assert row["lap"] == 2
    assert row["speed_kmh"] == 100.0
    assert row["brake"] is None  # missing stays missing, never zero


def test_frame_row_lap_override() -> None:
    f = C.Frame(t_s=0.0, values={}, lap=None)
    assert f.row(lap=7)["lap"] == 7


def test_empty_values_is_all_none() -> None:
    values = C.empty_values()
    assert set(values) == set(C.CHANNELS)
    assert all(v is None for v in values.values())


def test_slug_handles_umlauts_and_repeats() -> None:
    assert C.slug("Nürburgring Nordschleife") == "nurburgring-nordschleife"
    assert C.slug("Porsche 911 GT3 R") == "porsche-911-gt3-r"
    assert C.slug("  a -- b  ") == "a-b"
    assert C.slug("!!!") == "unknown"


def test_session_folder_name_shape() -> None:
    name = C.session_folder_name("2026-05-03T21:43:07Z", "AMS2", "Nürburgring Nordschleife", "Porsche 911 GT3 R")
    assert name == "2026-05-03_2143_ams2_nurburgring-nordschleife_porsche-911-gt3-r"


def test_finding_rejects_unknown_kind_and_zone() -> None:
    with pytest.raises(ValueError, match="unknown finding kind"):
        C.Finding("f1", "made_up", 1, None, None, 0.0, 0.1)
    with pytest.raises(ValueError, match="unknown zone"):
        C.Finding("f1", "early_brake", 1, None, "entry", 0.0, 0.1)


def test_tip_rejects_long_action() -> None:
    with pytest.raises(ValueError, match="90 characters"):
        C.Tip(1, None, "T1", "braking", "brake", 0.2, "x" * 91)


def test_ranking_is_total_and_input_order_does_not_matter() -> None:
    findings = [
        C.Finding("b", "late_throttle", 1, "t:1:2", "exit", 10.0, 0.30),
        C.Finding("a", "early_brake", 1, "t:1:2", "braking", 10.0, 0.30),
        C.Finding("c", "coast_lift_to_brake", 1, "t:1:1", None, 5.0, 0.10),
    ]
    expected = [f.finding_id for f in C.rank_findings(findings)]
    assert expected == ["a", "b", "c"]
    for perm in itertools.permutations(findings):
        assert [f.finding_id for f in C.rank_findings(perm)] == expected
