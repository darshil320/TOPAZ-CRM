"""Dining-table bundles (0056): a combo is two linked quote/order lines.

Pure: structural validation, product-kind validation, ordering and the grouping used by
documents. No DB, no network.
"""
from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID, uuid4

import pytest

from src.services import bundles
from src.services.bundles import BASE, TOP, BundleError


@dataclass(frozen=True)
class Line:
    qty: Decimal = Decimal(1)
    product_id: UUID | None = None
    bundle_id: UUID | None = None
    bundle_role: str | None = None
    tag: str = ""


def _combo(bid=None, *, qty=1, base_id=None, top_id=None):
    bid = bid or uuid4()
    return [
        Line(Decimal(qty), base_id or uuid4(), bid, BASE, "base"),
        Line(Decimal(qty), top_id or uuid4(), bid, TOP, "top"),
    ]


# ─── structure ────────────────────────────────────────────────────────────────

def test_plain_lines_need_no_bundle():
    bundles.validate_structure([Line(), Line()])


def test_a_complete_combo_is_valid():
    bundles.validate_structure([Line(), *_combo(), Line()])


@pytest.mark.parametrize("make", [
    lambda: [_combo()[0]],                                  # a base with no top
    lambda: [_combo()[1]],                                  # a top with no base
    lambda: [*_combo(bid=(b := uuid4())), Line(Decimal(1), uuid4(), b, BASE)],   # three lines
    lambda: [Line(Decimal(1), uuid4(), (b := uuid4()), BASE),
             Line(Decimal(1), uuid4(), b, BASE)],           # two bases, no top
])
def test_an_incomplete_or_oversized_combo_is_refused(make):
    with pytest.raises(BundleError):
        bundles.validate_structure(make())


def test_both_parts_must_have_the_same_quantity():
    with pytest.raises(BundleError, match="same quantity"):
        bid = uuid4()
        bundles.validate_structure([Line(Decimal(1), uuid4(), bid, BASE),
                                    Line(Decimal(2), uuid4(), bid, TOP)])


def test_mismatched_pair_with_different_bundle_ids_is_two_broken_combos():
    base = _combo()[0]
    top = _combo()[1]
    with pytest.raises(BundleError):
        bundles.validate_structure([base, top])


def test_both_parts_need_a_catalog_product():
    bid = uuid4()
    with pytest.raises(BundleError, match="catalog"):
        bundles.validate_structure([Line(Decimal(1), None, bid, BASE), Line(Decimal(1), uuid4(), bid, TOP)])


def test_role_without_id_or_id_without_role_is_refused():
    with pytest.raises(BundleError):
        bundles.validate_structure([Line(bundle_role=BASE)])
    with pytest.raises(BundleError):
        bundles.validate_structure([Line(bundle_id=uuid4())])


def test_an_unknown_role_is_refused():
    with pytest.raises(BundleError):
        bundles.validate_structure([Line(Decimal(1), uuid4(), uuid4(), "dining_chair")])


# ─── product kinds ────────────────────────────────────────────────────────────

def test_any_non_set_product_may_be_a_part_of_a_combo():
    """0057: a combo's parts come from the whole catalog (a dining set may use any
    existing product as its top or base), so kind no longer has to equal the role."""
    base_id, top_id = uuid4(), uuid4()
    items = _combo(base_id=base_id, top_id=top_id)
    for kinds in ({base_id: "dining_base", top_id: "dining_top"},
                  {base_id: "standard", top_id: "standard"},
                  {base_id: "dining_top", top_id: "dining_base"}):
        bundles.validate_kinds(items, kinds)


def test_a_set_cannot_be_a_part_of_a_combo():
    base_id, top_id = uuid4(), uuid4()
    with pytest.raises(BundleError, match="Dining Top.*set"):
        bundles.validate_kinds(_combo(base_id=base_id, top_id=top_id),
                               {base_id: "standard", top_id: "set"})


def test_an_unknown_product_is_refused():
    base_id, top_id = uuid4(), uuid4()
    with pytest.raises(BundleError, match="no longer exists"):
        bundles.validate_kinds(_combo(base_id=base_id, top_id=top_id), {base_id: "dining_base"})


def test_plain_lines_are_not_kind_checked():
    bundles.validate_kinds([Line(Decimal(1), uuid4())], {})


# ─── ordering ─────────────────────────────────────────────────────────────────

def test_normalize_puts_base_then_top_together_at_the_first_member():
    bid = uuid4()
    a, b = Line(tag="a"), Line(tag="b")
    top = Line(Decimal(1), uuid4(), bid, TOP, "top")
    base = Line(Decimal(1), uuid4(), bid, BASE, "base")
    out = bundles.normalize_order([a, top, b, base])
    assert [x.tag for x in out] == ["a", "base", "top", "b"]


def test_normalize_leaves_a_clean_list_alone_and_does_not_mutate():
    items = [Line(tag="a"), *_combo(), Line(tag="b")]
    snapshot = list(items)
    assert bundles.normalize_order(items) == snapshot
    assert items == snapshot


# ─── grouping for documents ───────────────────────────────────────────────────

def _row(role=None, bid=None, **over):
    base = {"description": "x", "qty": Decimal(1), "unit_price": Decimal(100),
            "line_total": Decimal(100), "bundle_id": bid, "bundle_role": role}
    return {**base, **over}


def test_group_rows_pairs_the_parts_in_place():
    bid = str(uuid4())
    rows = [_row(description="sofa"),
            _row(TOP, bid, description="top", unit_price=Decimal(35000), line_total=Decimal(70000),
                 qty=Decimal(2)),
            _row(BASE, bid, description="base", unit_price=Decimal(25000), line_total=Decimal(50000),
                 qty=Decimal(2))]
    grouped = bundles.group_rows(rows)
    assert [g["kind"] for g in grouped] == ["single", "bundle"]
    g = grouped[1]
    assert g["base"]["description"] == "base" and g["top"]["description"] == "top"
    assert g["qty"] == Decimal(2)
    assert g["set_price"] == Decimal(60000)
    assert g["combined_total"] == Decimal(120000)


def test_group_rows_degrades_a_broken_bundle_to_singles():
    bid = str(uuid4())
    grouped = bundles.group_rows([_row(BASE, bid)])
    assert [g["kind"] for g in grouped] == ["single"]


def test_group_rows_keeps_plain_order():
    grouped = bundles.group_rows([_row(description="a"), _row(description="b")])
    assert [g["item"]["description"] for g in grouped] == ["a", "b"]


# ─── public page: group keys without exposing the real ids ────────────────────

def test_public_items_get_opaque_group_keys():
    real_a, real_b = str(uuid4()), str(uuid4())
    items = [_row(description="sofa"),
             _row(BASE, real_a), _row(TOP, real_a),
             _row(BASE, real_b), _row(TOP, real_b)]
    out = bundles.anonymize_bundle_ids(items)
    keys = [i["bundle_id"] for i in out]
    assert keys == [None, "b1", "b1", "b2", "b2"]
    assert real_a not in str(out) and real_b not in str(out)
    assert [i["bundle_role"] for i in out[1:3]] == [BASE, TOP]
    assert items[1]["bundle_id"] == real_a                      # input untouched
