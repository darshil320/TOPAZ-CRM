"""Stock ledger rows + derived stock status for dining components (0056). Pure."""
import pytest

from src.services import stock_ledger as sl

A, B, C = "loc-a", "loc-b", "loc-c"


def test_movements_only_for_locations_that_changed():
    rows = sl.movement_rows({A: 5, B: 2}, {A: 5, B: 4, C: 1}, reason="adjustment", note="recount")
    assert rows == [
        {"location_id": B, "delta": 2, "quantity_after": 4, "reason": "adjustment", "note": "recount"},
        {"location_id": C, "delta": 1, "quantity_after": 1, "reason": "adjustment", "note": "recount"},
    ]


def test_a_decrease_is_a_negative_delta():
    [row] = sl.movement_rows({A: 5}, {A: 3}, reason="adjustment", note=None)
    assert row["delta"] == -2 and row["quantity_after"] == 3 and row["note"] is None


def test_a_new_product_opens_with_initial_rows_and_zero_rows_are_skipped():
    rows = sl.movement_rows({}, {A: 4, B: 0}, reason="initial", note=None)
    assert [(r["location_id"], r["delta"]) for r in rows] == [(A, 4)]


def test_no_change_no_rows():
    assert sl.movement_rows({A: 1}, {A: 1}, reason="adjustment", note="x") == []


def test_total_after_merges_untouched_locations():
    assert sl.total_after({A: 5, B: 2}, {B: 0, C: 3}) == 5 + 0 + 3
    assert sl.total_after({}, {A: 2}) == 2


@pytest.mark.parametrize("total, requested, expected", [
    (0, "in_stock", "out_of_stock"),
    (1, "in_stock", "low_stock"),
    (2, "out_of_stock", "low_stock"),      # threshold is inclusive
    (3, "out_of_stock", "in_stock"),
    (0, "made_to_order", "made_to_order"),  # a deliberate choice is never overridden
    (9, "made_to_order", "made_to_order"),
])
def test_derived_status_follows_the_count(total, requested, expected):
    assert sl.derive_stock_status(total, requested, low_threshold=2) == expected
