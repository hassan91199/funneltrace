import hashlib
import hmac
import json
from pathlib import Path

import httpx
import pytest

from funneltrace.interfaces import SendError
from funneltrace.whatsapp import (
    WhatsAppCloudSender,
    mask_phone,
    parse_cloud_payload,
    verify_signature,
)

FIXTURES = Path(__file__).parent / "fixtures" / "whatsapp"


def fixture(name):
    return json.loads((FIXTURES / name).read_text())


def test_signature_must_match_the_raw_body_and_secret():
    body = b'{"a": 1}'
    good = "sha256=" + hmac.new(b"secret", body, hashlib.sha256).hexdigest()
    assert verify_signature("secret", body, good)
    assert not verify_signature("secret", body + b" ", good)  # body changed
    assert not verify_signature("other", body, good)  # wrong secret
    assert not verify_signature("secret", body, good.replace("sha256=", ""))  # no prefix
    assert not verify_signature("secret", body, None)
    assert not verify_signature("secret", body, "")
    assert not verify_signature("", body, good)  # an unset secret never validates


def test_a_text_message_is_parsed_with_the_profile_name():
    (msg,) = parse_cloud_payload(fixture("text_message.json"))
    assert msg.wa_message_id == "wamid.TEXT1"
    assert msg.sender == "14155550142"
    assert msg.profile_name == "Sarah M"
    assert msg.text == "Hi, my furnace died. Can someone call me today?"
    assert msg.type == "text"


def test_the_real_delivery_shape_has_user_ids_that_are_ignored():
    # text_message.json is a real Meta delivery (numbers and names replaced); Meta adds
    # user_id and from_user_id next to wa_id and from.
    payload = fixture("text_message.json")
    value = payload["entry"][0]["changes"][0]["value"]
    assert "user_id" in value["contacts"][0]
    assert "from_user_id" in value["messages"][0]
    (msg,) = parse_cloud_payload(payload)
    assert msg.sender == value["messages"][0]["from"]


def test_every_message_in_a_delivery_is_returned_with_its_own_contact():
    first, second = parse_cloud_payload(fixture("two_messages.json"))
    assert (first.profile_name, second.profile_name) == ("Sarah M", "Priya")
    assert (first.text, second.text) == ("first", "second")


def test_non_text_messages_are_returned_without_text_so_the_caller_can_ignore_them():
    (msg,) = parse_cloud_payload(fixture("image_message.json"))
    assert msg.type == "image" and msg.text is None


def test_status_updates_carry_no_messages():
    assert parse_cloud_payload(fixture("status_update.json")) == []


def test_a_missing_profile_name_is_empty_not_an_error():
    (msg,) = parse_cloud_payload(fixture("no_profile_name.json"))
    assert msg.profile_name == ""


@pytest.mark.parametrize("junk", [{}, {"entry": "x"}, {"entry": [{"changes": [{}]}]}, []])
def test_unexpected_shapes_yield_nothing_instead_of_raising(junk):
    assert parse_cloud_payload(junk) == []


def test_a_parsed_message_becomes_the_same_inbound_lead_as_before():
    (msg,) = parse_cloud_payload(fixture("text_message.json"))
    inbound = msg.to_inbound()
    assert inbound.channel == "whatsapp"
    assert inbound.name == "Sarah M"
    assert inbound.normalized_phone == "14155550142"
    assert inbound.message == msg.text
    assert inbound.external_id == "wamid.TEXT1"


def test_numbers_are_masked_to_the_last_four_digits():
    assert mask_phone("14155550142") == "•••• 0142"
    assert "415" not in mask_phone("+1 (415) 555-0142")
    assert mask_phone(None) == ""
    assert mask_phone("12") == "••••"


def sender_with(handler):
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return WhatsAppCloudSender("TOKEN", "PHONEID", "v99.0", client=client)


def test_send_posts_a_free_form_text_with_the_bearer_token():
    seen = {}

    def handler(request):
        seen["url"] = str(request.url)
        seen["auth"] = request.headers["authorization"]
        seen["json"] = json.loads(request.content)
        return httpx.Response(200, json={"messages": [{"id": "wamid.OUT"}]})

    result = sender_with(handler).send_text("14155550142", "On our way.")
    assert result.message_id == "wamid.OUT"
    assert seen["url"] == "https://graph.facebook.com/v99.0/PHONEID/messages"
    assert seen["auth"] == "Bearer TOKEN"
    assert seen["json"] == {
        "messaging_product": "whatsapp",
        "to": "14155550142",
        "type": "text",
        "text": {"body": "On our way."},
    }


@pytest.mark.parametrize(
    "code,kind",
    [
        (131030, "recipient_not_allowed"),
        (131047, "window_expired"),
        (190, "auth"),
        (4, "rate_limit"),
        (80007, "rate_limit"),
        (131000, "other"),
    ],
)
def test_graph_errors_are_classified(code, kind):
    def handler(request):
        return httpx.Response(400, json={"error": {"message": "boom", "code": code}})

    with pytest.raises(SendError) as caught:
        sender_with(handler).send_text("1", "x")
    assert caught.value.kind == kind
    assert "boom" in str(caught.value)


def test_a_non_json_failure_and_a_network_failure_are_still_send_errors():
    with pytest.raises(SendError) as caught:
        sender_with(lambda r: httpx.Response(502, text="bad gateway")).send_text("1", "x")
    assert caught.value.kind == "other"

    def down(request):
        raise httpx.ConnectError("no route")

    with pytest.raises(SendError) as caught:
        sender_with(down).send_text("1", "x")
    assert caught.value.kind == "other"


def test_the_sender_needs_its_credentials():
    with pytest.raises(SendError) as caught:
        WhatsAppCloudSender("", "PHONEID", "v99.0")
    assert caught.value.kind == "not_configured"
    with pytest.raises(SendError):
        WhatsAppCloudSender("TOKEN", "", "v99.0")
