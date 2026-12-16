"""Product sets — pure rules (0057). No DB.

A set is a parent product made of other products. Two shapes today:

  * template 'dining'  exactly a TOP and a BASE, one each (quoted as the 0056 combo)
  * no template        a custom set — any 2..50 distinct parts with a free-text role

Parts are any existing product except another set (no nesting).
"""
from uuid import uuid4

import pytest

from src.services import product_sets
from src.services.product_sets import Part, SetError


def part(role="top", quantity=1, child_id=None):
    return Part(child_id=child_id or uuid4(), role=role, quantity=quantity)


# ─── shape: dining ───────────────────────────────────────────────────────────

def test_a_dining_set_is_exactly_a_top_and_a_base():
    out = product_sets.validate_parts("dining", [part("Base"), part(" TOP ")])
    assert [p.role for p in out] == ["top", "base"]       # canonical roles, top first


@pytest.mark.parametrize("roles", [["top"], ["top", "top"], ["base", "base"], ["top", "base", "top"],
                                   ["top", "legs"], ["seat", "back"]])
def test_a_dining_set_with_any_other_shape_is_refused(roles):
    with pytest.raises(SetError, match="Dining set"):
        product_sets.validate_parts("dining", [part(r) for r in roles])


def test_dining_parts_are_one_each():
    with pytest.raises(SetError, match="one of each"):
        product_sets.validate_parts("dining", [part("top", 2), part("base")])


# ─── shape: custom ───────────────────────────────────────────────────────────

def test_a_custom_set_takes_any_roles_and_quantities_and_keeps_order():
    parts = [part("Sofa"), part("Ottoman", 2), part("Side table", 3)]
    out = product_sets.validate_parts(None, parts)
    assert [(p.role, p.quantity) for p in out] == [("Sofa", 1), ("Ottoman", 2), ("Side table", 3)]
    assert [p.child_id for p in out] == [p.child_id for p in parts]


def test_a_set_needs_at_least_two_parts():
    for parts in ([], [part("only")]):
        with pytest.raises(SetError, match="at least two"):
            product_sets.validate_parts(None, parts)


def test_a_set_has_a_part_limit():
    many = [part(f"r{i}") for i in range(product_sets.MAX_PARTS + 1)]
    with pytest.raises(SetError, match="at most"):
        product_sets.validate_parts(None, many)
    product_sets.validate_parts(None, many[:-1])


def test_the_same_product_cannot_be_two_parts():
    shared = uuid4()
    with pytest.raises(SetError, match="more than once"):
        product_sets.validate_parts(None, [part("a", child_id=shared), part("b", child_id=shared)])


def test_a_dining_set_cannot_use_one_product_for_both_roles():
    shared = uuid4()
    with pytest.raises(SetError, match="different product") as exc:
        product_sets.validate_parts("dining", [part("top", child_id=shared), part("base", child_id=shared)])
    assert "quantity" not in str(exc.value)          # raising it would just hit "one of each"


def test_a_set_cannot_contain_itself():
    me = uuid4()
    with pytest.raises(SetError, match="itself"):
        product_sets.validate_parts(None, [part("a", child_id=me), part("b")], parent_id=me)


@pytest.mark.parametrize("role", ["", "   ", "x" * 41])
def test_a_role_is_one_to_forty_characters(role):
    with pytest.raises(SetError, match="role"):
        product_sets.validate_parts(None, [part(role), part("ok")])


@pytest.mark.parametrize("quantity", [0, -1, 1001])
def test_a_quantity_is_one_to_a_thousand(quantity):
    with pytest.raises(SetError, match="quantity"):
        product_sets.validate_parts(None, [part("a", quantity), part("b")])


def test_an_unknown_template_is_refused():
    with pytest.raises(SetError, match="template"):
        product_sets.validate_parts("bedroom", [part("a"), part("b")])


def test_validation_returns_new_parts_and_never_mutates_its_input():
    parts = [part(" Top "), part("base")]
    before = [(p.child_id, p.role, p.quantity) for p in parts]
    out = product_sets.validate_parts("dining", parts)
    assert [(p.child_id, p.role, p.quantity) for p in parts] == before
    assert out is not parts


def test_templates_are_a_registry():
    assert product_sets.is_template("dining") and not product_sets.is_template("sofa")
    assert product_sets.is_template(None)


# ─── the parts must be real, non-set products ────────────────────────────────

def test_every_part_must_exist_and_none_may_be_a_set():
    a, b = part("a"), part("b")
    product_sets.validate_children([a, b], {a.child_id: "standard", b.child_id: "dining_top"})
    with pytest.raises(SetError, match="no longer exists"):
        product_sets.validate_children([a, b], {a.child_id: "standard"})
    with pytest.raises(SetError, match="cannot itself be a set"):
        product_sets.validate_children([a, b], {a.child_id: "standard", b.child_id: "set"})


# ─── template/kind agreement ─────────────────────────────────────────────────

def test_only_a_set_carries_a_template():
    product_sets.check_template("set", "dining")
    product_sets.check_template("set", None)
    product_sets.check_template("standard", None)
    with pytest.raises(SetError, match="Only a set"):
        product_sets.check_template("standard", "dining")
    with pytest.raises(SetError, match="template"):
        product_sets.check_template("set", "bedroom")
