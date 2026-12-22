"""The offer price (0058): an optional, GST-INCLUSIVE price staff set per product and
customers see behind "View offer" on the QR page.

Stored GST-inclusive on purpose — it is the final number a customer pays, so it works the
same for a set (whose parts may carry different GST rates) as for a single product.
"""
from decimal import Decimal

import pytest
from pydantic import ValidationError

from src.api import products
from tests.test_products_route import _body, _create, wired  # noqa: F401  (fixture)


def test_offer_price_is_optional():
    assert _body().offer_price is None


def test_offer_price_is_written_with_the_product(wired):  # noqa: F811
    _create(wired, offer_price="45000")
    assert wired["created"][0]["offer_price"] == Decimal(45000)


@pytest.mark.parametrize("bad", ["0", "-1", "abc", "99999999999"])
def test_a_bad_offer_price_is_refused_at_the_boundary(bad):
    with pytest.raises(ValidationError):
        _body(offer_price=bad)


def test_offer_must_be_below_the_regular_price_incl_gst():
    # 42000 + 18% GST = 49560: an "offer" at or above it is a mistake, not an offer.
    with pytest.raises(ValidationError, match="lower than the regular price"):
        _body(offer_price="49560")
    assert _body(offer_price="49559.99").offer_price == Decimal("49559.99")


def test_an_offer_without_a_regular_price_is_allowed():
    assert _body(base_price=None, offer_price="30000").offer_price == Decimal(30000)


def test_a_set_keeps_its_offer_price_but_never_a_base_price():
    body = products.ProductSave(name="Oslo Set", kind="set", set_template="dining",
                                base_price="100", offer_price="55000")
    fields = body.fields_for_write({})
    assert fields["base_price"] is None and fields["offer_price"] == Decimal(55000)
