"""Quotation document: a dining-table combo prints as ONE table row group showing
(1) Dining Base individual price, (2) Dining Top individual price, (3) the combined
total — instead of two unrelated lines (0056)."""
from decimal import Decimal

import pytest

from src.services.quote_html import build_quote_context, render_quote_html

BID = "b1111111-1111-1111-1111-111111111111"


def _item(desc, price, total, role=None, bid=None, qty=1, **over):
    return {"description": desc, "dimensions": None, "material": None, "fabric": None,
            "polish": None, "customization": None, "qty": Decimal(qty), "unit": "nos",
            "unit_price": Decimal(price), "hsn": "9403", "gst_rate": Decimal("18.00"),
            "line_total": Decimal(total), "bundle_id": bid, "bundle_role": role, **over}


def _quote(items):
    return {"quote_no": "QTN-1", "revision_no": 1, "status": "sent", "created_at": "2026-12-15",
            "valid_until": "2026-12-30", "place_of_supply": "GJ",
            "subtotal": Decimal(61000), "discount_amount": Decimal(0),
            "taxable_value": Decimal(61000), "cgst": Decimal(5490), "sgst": Decimal(5490),
            "igst": Decimal(0), "grand_total": Decimal(71980), "terms": "", "notes": "",
            "items": items}


def _combo_quote(qty=1):
    return _quote([
        _item("Chair", "1000", "1000"),
        _item("Oslo Base", "25000", 25000 * qty, "dining_base", BID, qty,
              dimensions="72in", material="Teak"),
        _item("Marble Top", "35000", 35000 * qty, "dining_top", BID, qty, polish="Matte"),
    ])


def test_a_combo_is_one_numbered_row_with_both_parts_and_the_combined_total():
    ctx = build_quote_context(_combo_quote(), {"name": "Hemant", "phone": ""})
    assert [r["kind"] for r in ctx["items"]] == ["single", "bundle"]
    assert [r["sr"] for r in ctx["items"]] == [1, 2]           # a combo is ONE serial number
    combo = ctx["items"][1]
    assert combo["title"] == "Dining Table"
    assert [c["label"] for c in combo["components"]] == ["Dining Base", "Dining Top"]
    assert [c["unit_price"] for c in combo["components"]] == ["25,000.00", "35,000.00"]
    assert combo["components"][0]["specs"] == "72in · Teak"
    assert combo["set_price"] == "60,000.00"
    assert combo["combined_total"] == "60,000.00"


def test_quantity_multiplies_the_combined_total_not_the_individual_rates():
    combo = build_quote_context(_combo_quote(qty=3), {"name": "H", "phone": ""})["items"][1]
    assert combo["qty"] == Decimal(3)
    assert combo["set_price"] == "60,000.00"
    assert combo["combined_total"] == "1,80,000.00"
    assert [c["line_total"] for c in combo["components"]] == ["75,000.00", "1,05,000.00"]


def test_plain_quotes_are_unchanged():
    ctx = build_quote_context(_quote([_item("Chair", "1000", "1000")]), {"name": "H", "phone": ""})
    [row] = ctx["items"]
    assert row["kind"] == "single" and row["description"] == "Chair" and row["line_total"] == "1,000.00"


def test_a_part_photo_turns_the_photo_column_on():
    q = _combo_quote()
    q["items"][1]["photo_data_uri"] = "data:image/png;base64,AAAA"
    assert build_quote_context(q, {"name": "H", "phone": ""})["has_photos"] is True


def test_the_rendered_html_shows_the_three_figures():
    pytest.importorskip("jinja2")
    html = render_quote_html(_combo_quote(), {"name": "Hemant", "phone": ""})
    for needle in ("Dining Table", "Dining Base", "Oslo Base", "25,000.00",
                   "Dining Top", "Marble Top", "35,000.00", "Combined Total", "before GST", "60,000.00"):
        assert needle in html, needle
