from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient

from funneltrace.api import create_app
from funneltrace.config import WhatsAppSettings
from funneltrace.interfaces import SendError
from funneltrace.repository import InMemoryLeadRepository
from tests.fakes import FakeCrm, FakeLLM, FakeSender

SCORE = {"category": "hot", "confidence": 0.9, "reasoning": "Urgent."}
DRAFT = {"subject": "Re: furnace", "body": "We can visit this week."}
FORM = {
    "name": "Sarah",
    "email": "sarah@x.co",
    "phone": "+1 415 555 0142",
    "message": "Furnace died.",
}
CHAT = {"from": "14155550142", "profile_name": "Sarah M", "text": "call me today"}
FULL_NUMBER = "14155550142"


def make(sender=None, crm=None, whatsapp=None):
    repo = InMemoryLeadRepository()
    crm = crm or FakeCrm()
    app = create_app(
        repo=repo,
        llm=FakeLLM(score=SCORE, draft=DRAFT),
        crm=crm,
        sender=sender,
        whatsapp=whatsapp or WhatsAppSettings(),
    )
    return TestClient(app), repo, crm


def approve(client, payload=CHAT, path="/webhooks/whatsapp"):
    lead = client.post(path, json=payload).json()
    resp = client.post(f"/drafts/{lead['draft']['id']}/approve")
    assert resp.status_code == 200
    return lead["lead_id"], resp.json()


def event(repo, lead_id, type):
    return [e for e in repo.events_for(lead_id) if e.type == type]


def test_approving_a_whatsapp_draft_sends_the_text_to_the_leads_number():
    sender = FakeSender()
    client, repo, _ = make(sender)
    lead_id, out = approve(client)
    assert sender.sent == [(FULL_NUMBER, "We can visit this week.")]
    (sent,) = event(repo, lead_id, "reply_sent")
    assert sent.payload == {
        "channel": "whatsapp",
        "to": "•••• 0142",
        "message_id": "wamid.sent1",
        "draft_id": out["draft"]["id"],
    }
    assert out["reply"]["status"] == "sent"
    assert event(repo, lead_id, "would_send") == []


def test_no_event_or_response_exposes_the_full_number():
    client, repo, _ = make(FakeSender())
    lead_id, out = approve(client)
    shown = [str(e.payload) for e in repo.events_for(lead_id) if e.type != "lead_received"]
    assert FULL_NUMBER not in " ".join(shown) and FULL_NUMBER not in str(out)


def test_a_refused_send_is_traced_with_its_reason_and_the_approval_and_crm_stand():
    sender = FakeSender(error=SendError("recipient_not_allowed", "not in allowed list"))
    client, repo, crm = make(sender)
    lead_id, out = approve(client)
    assert out["draft"]["status"] == "approved"
    (failed,) = event(repo, lead_id, "reply_failed")
    assert failed.payload["kind"] == "recipient_not_allowed"
    assert failed.payload["error"] == "not in allowed list"
    assert failed.payload["to"] == "•••• 0142"
    assert event(repo, lead_id, "reply_sent") == []
    assert len(crm.calls) == 1 and event(repo, lead_id, "crm_synced")
    assert out["reply"]["status"] == "failed"


def test_outside_the_24_hour_window_nothing_is_sent_and_the_trace_says_why():
    sender = FakeSender()
    client, repo, _ = make(sender)
    lead = client.post("/webhooks/whatsapp", json=CHAT).json()
    repo._received[lead["lead_id"]] = [("whatsapp", datetime.now(UTC) - timedelta(hours=25))]
    client.post(f"/drafts/{lead['draft']['id']}/approve")
    assert sender.sent == []
    (failed,) = event(repo, lead["lead_id"], "reply_failed")
    assert failed.payload["kind"] == "window_expired"


def test_just_inside_the_window_still_sends():
    sender = FakeSender()
    client, repo, _ = make(sender)
    lead = client.post("/webhooks/whatsapp", json=CHAT).json()
    almost = datetime.now(UTC) - timedelta(hours=23, minutes=55)
    repo._received[lead["lead_id"]] = [("whatsapp", almost)]
    client.post(f"/drafts/{lead['draft']['id']}/approve")
    assert len(sender.sent) == 1


def test_missing_credentials_are_traced_not_raised():
    client, repo, _ = make(sender=None, whatsapp=WhatsAppSettings())
    lead_id, out = approve(client)
    assert out["draft"]["status"] == "approved"
    (failed,) = event(repo, lead_id, "reply_failed")
    assert failed.payload["kind"] == "not_configured"


def test_a_web_form_reply_is_logged_not_sent():
    sender = FakeSender()
    client, repo, _ = make(sender)
    lead_id, out = approve(client, FORM, "/webhooks/web-form")
    assert sender.sent == []
    (logged,) = event(repo, lead_id, "reply_logged")
    assert logged.payload == {
        "channel": "web_form",
        "to": "sarah@x.co",
        "subject": "Re: furnace",
        "body": "We can visit this week.",
        "draft_id": out["draft"]["id"],
        "reason": "email is not connected, the reply is logged only",
    }
    assert out["reply"]["status"] == "logged"


def test_a_lead_who_used_both_channels_is_answered_where_they_last_wrote():
    sender = FakeSender()
    client, repo, _ = make(sender)
    client.post("/webhooks/web-form", json=FORM)
    lead = client.post("/webhooks/whatsapp", json=CHAT).json()
    client.post(f"/drafts/{lead['draft']['id']}/approve")
    assert len(sender.sent) == 1


def test_rejecting_sends_nothing():
    sender = FakeSender()
    client, repo, _ = make(sender)
    lead = client.post("/webhooks/whatsapp", json=CHAT).json()
    client.post(f"/drafts/{lead['draft']['id']}/reject")
    assert sender.sent == []
    assert not any(e.type.startswith("reply_") for e in repo._events)
