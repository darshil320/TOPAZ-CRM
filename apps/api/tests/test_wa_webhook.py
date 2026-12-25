"""Unit tests for Meta webhook payload parsers (no DB required)."""
import pytest

from src.services.wa_webhook import parse_inbound_messages, parse_status_updates


def _payload(value: dict) -> dict:
    return {"entry": [{"changes": [{"value": value}]}]}


def test_parse_inbound_text_message():
    payload = _payload(
        {
            "messages": [
                {
                    "type": "text",
                    "from": "919876543210",
                    "id": "wamid.abc123",
                    "timestamp": "1751500000",
                    "text": {"body": "Is the sofa still available?"},
                }
            ]
        }
    )
    messages = parse_inbound_messages(payload)
    assert len(messages) == 1
    assert messages[0].wa_id == "919876543210"
    assert messages[0].wamid == "wamid.abc123"
    assert messages[0].text == "Is the sofa still available?"
    assert messages[0].received_at.startswith("2025") or messages[0].received_at.startswith("2026")


def test_missing_fields_ignored():
    payload = _payload(
        {"messages": [{"type": "text", "from": "", "id": "wamid.x", "text": {"body": "hi"}}]}
    )
    assert parse_inbound_messages(payload) == []


def test_empty_payload_safe():
    assert parse_inbound_messages({}) == []
    assert parse_status_updates({}) == []


def test_parse_status_updates():
    payload = _payload(
        {
            "statuses": [
                {"id": "wamid.abc", "status": "delivered"},
                {"id": "wamid.def", "status": "read"},
            ]
        }
    )
    updates = parse_status_updates(payload)
    assert [(u.wamid, u.status) for u in updates] == [
        ("wamid.abc", "delivered"),
        ("wamid.def", "read"),
    ]


def test_unknown_status_values_ignored():
    payload = _payload({"statuses": [{"id": "wamid.abc", "status": "warning"}]})
    assert parse_status_updates(payload) == []


def test_multiple_entries_and_changes():
    payload = {
        "entry": [
            {"changes": [{"value": {"statuses": [{"id": "w1", "status": "sent"}]}}]},
            {"changes": [{"value": {"statuses": [{"id": "w2", "status": "failed"}]}}]},
        ]
    }
    updates = parse_status_updates(payload)
    assert len(updates) == 2


def test_malformed_change_value_ignored():
    payload = {"entry": [{"changes": [{"value": "not-a-dict"}]}]}
    assert parse_inbound_messages(payload) == []
    assert parse_status_updates(payload) == []


# ─── 0061: nothing a customer sends is dropped ────────────────────────────────

def _msg(**over):
    return {"from": "919876543210", "id": "wamid.m", "timestamp": "1751500000", **over}


@pytest.mark.parametrize("msg,text,has_text", [
    ({"type": "image", "image": {"id": "1"}}, "[Photo]", False),
    ({"type": "image", "image": {"id": "1", "caption": "this one?"}}, "[Photo] this one?", True),
    ({"type": "audio", "audio": {"id": "1"}}, "[Voice message]", False),
    ({"type": "button", "button": {"text": "Interested"}}, "Interested", True),
    ({"type": "interactive", "interactive": {"button_reply": {"title": "Yes"}}}, "Yes", True),
])
def test_every_kind_of_reply_is_kept(msg, text, has_text):
    [parsed] = parse_inbound_messages(_payload({"messages": [_msg(**msg)]}))
    assert (parsed.text, parsed.has_text) == (text, has_text)


def test_unknown_types_arrive_with_a_label():
    [parsed] = parse_inbound_messages(_payload({"messages": [_msg(type="unsupported")]}))
    assert "not supported" in parsed.text and not parsed.has_text


@pytest.mark.parametrize("kind", ["reaction", "system"])
def test_reactions_and_system_notices_are_not_replies(kind):
    assert parse_inbound_messages(_payload({"messages": [_msg(type=kind)]})) == []


def test_profile_name_and_ad_are_read():
    [parsed] = parse_inbound_messages(_payload({
        "contacts": [{"wa_id": "919876543210", "profile": {"name": "Hemant"}}],
        "messages": [_msg(type="text", text={"body": "hi"}, referral={"headline": "Diwali sofas"})],
    }))
    assert parsed.profile_name == "Hemant" and parsed.ad_detail == "Ad: Diwali sofas"


def test_failure_reason_is_read():
    [u] = parse_status_updates(_payload({"statuses": [{
        "id": "wamid.f", "status": "failed",
        "errors": [{"code": 131049, "title": "Not delivered", "error_data": {"details": "Ecosystem"}}],
    }]}))
    assert (u.error_code, u.error_detail) == (131049, "Not delivered — Ecosystem")


def test_failure_without_a_reason_is_still_a_failure():
    [u] = parse_status_updates(_payload({"statuses": [{"id": "w", "status": "failed"}]}))
    assert (u.status, u.error_code, u.error_detail) == ("failed", None, None)
