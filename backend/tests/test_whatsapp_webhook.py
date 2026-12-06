import hashlib
import hmac
from pathlib import Path

from fastapi.testclient import TestClient

from funneltrace.api import create_app
from funneltrace.config import WhatsAppSettings
from funneltrace.repository import InMemoryLeadRepository
from tests.fakes import FakeCrm, FakeLLM, FakeSender

FIXTURES = Path(__file__).parent / "fixtures" / "whatsapp"
SECRET = "app-secret"
SETTINGS = WhatsAppSettings(verify_token="verify-me", app_secret=SECRET)
SCORE = {"category": "hot", "confidence": 0.9, "reasoning": "Urgent."}
DRAFT = {"subject": "Re: furnace", "body": "We can visit this week."}
URL = "/webhooks/whatsapp/cloud"


def make(settings=SETTINGS):
    repo = InMemoryLeadRepository()
    llm = FakeLLM(score=SCORE, draft=DRAFT)
    app = create_app(repo=repo, llm=llm, crm=FakeCrm(), sender=FakeSender(), whatsapp=settings)
    return TestClient(app), repo


def body_of(name):
    return (FIXTURES / name).read_bytes()


def sign(body, secret=SECRET):
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def deliver(client, name="text_message.json", signature=None):
    body = body_of(name)
    headers = {"X-Hub-Signature-256": signature or sign(body), "Content-Type": "application/json"}
    return client.post(URL, content=body, headers=headers)


def types(repo):
    return [e.type for e in repo._events]


def test_the_handshake_echoes_the_challenge_for_the_right_token():
    client, _ = make()
    params = {"hub.mode": "subscribe", "hub.verify_token": "verify-me", "hub.challenge": "12345"}
    resp = client.get(URL, params=params)
    assert resp.status_code == 200 and resp.text == "12345"


def test_the_handshake_refuses_a_wrong_token_a_wrong_mode_and_an_unconfigured_app():
    client, _ = make()
    base = {"hub.mode": "subscribe", "hub.verify_token": "verify-me", "hub.challenge": "1"}
    assert client.get(URL, params={**base, "hub.verify_token": "nope"}).status_code == 403
    assert client.get(URL, params={**base, "hub.mode": "unsubscribe"}).status_code == 403
    unconfigured, _ = make(WhatsAppSettings())
    assert unconfigured.get(URL, params=base).status_code == 403


def test_a_signed_message_becomes_a_scored_lead_with_a_pending_draft():
    client, repo = make()
    resp = deliver(client)
    assert resp.status_code == 200
    (record,) = repo.records
    assert record.name == "Sarah M" and record.normalized_phone == "14155550142"
    assert types(repo) == ["lead_received", "dedup_decision", "scored", "drafted"]
    (draft,) = repo.list_drafts("pending")
    assert draft.lead_id == record.lead_id


def test_a_bad_or_missing_signature_is_refused_and_stores_nothing():
    client, repo = make()
    assert deliver(client, signature=sign(body_of("text_message.json"), "wrong")).status_code == 403
    assert client.post(URL, content=body_of("text_message.json")).status_code == 403
    assert repo.records == [] and repo._events == []


def test_without_an_app_secret_nothing_is_accepted():
    client, repo = make(WhatsAppSettings(verify_token="v"))
    body = body_of("text_message.json")
    resp = client.post(URL, content=body, headers={"X-Hub-Signature-256": sign(body, "")})
    assert resp.status_code == 403 and repo.records == []


def test_a_retried_delivery_is_not_stored_twice():
    client, repo = make()
    assert deliver(client).status_code == 200
    assert deliver(client).status_code == 200
    assert len(repo.leads) == 1
    assert types(repo).count("lead_received") == 1


def test_every_message_in_one_delivery_is_processed():
    client, repo = make()
    deliver(client, "two_messages.json")
    assert sorted(r.name for r in repo.records) == ["Priya", "Sarah M"]


def test_status_updates_are_acknowledged_and_ignored():
    client, repo = make()
    assert deliver(client, "status_update.json").status_code == 200
    assert repo.records == [] and repo._events == []


def test_non_text_messages_are_traced_as_ignored_and_not_scored():
    client, repo = make()
    assert deliver(client, "image_message.json").status_code == 200
    assert repo.records == []
    (event,) = repo._events
    assert event.type == "message_ignored" and event.lead_id is None
    assert event.payload == {
        "channel": "whatsapp",
        "type": "image",
        "reason": "only text messages are handled",
    }


def test_malformed_json_with_a_valid_signature_is_a_400():
    client, repo = make()
    body = b"{not json"
    resp = client.post(URL, content=body, headers={"X-Hub-Signature-256": sign(body)})
    assert resp.status_code == 400 and repo.records == []


def test_a_whatsapp_message_merges_into_the_web_form_lead_with_the_same_phone():
    client, repo = make()
    client.post(
        "/webhooks/web-form",
        json={
            "name": "Sarah Mitchell",
            "email": "s@x.co",
            "phone": "+1 415 555 0142",
            "message": "form",
        },
    )
    deliver(client)
    assert len(repo.records) == 1
    decisions = [e.payload["is_new"] for e in repo._events if e.type == "dedup_decision"]
    assert decisions == [True, False]


def test_scoring_failure_still_acknowledges_the_delivery():
    from funneltrace.interfaces import LLMRefusal

    repo = InMemoryLeadRepository()
    llm = FakeLLM(json_responses=[LLMRefusal("no")])
    client = TestClient(
        create_app(repo=repo, llm=llm, crm=FakeCrm(), sender=FakeSender(), whatsapp=SETTINGS)
    )
    assert deliver(client).status_code == 200
    assert "score_failed" in types(repo)
