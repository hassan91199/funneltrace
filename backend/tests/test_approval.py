from fastapi.testclient import TestClient

from funneltrace.api import create_app
from funneltrace.interfaces import LLMRefusal
from funneltrace.repository import InMemoryLeadRepository
from tests.fakes import FakeCrm, FakeLLM, FakeSender

FORM = {
    "name": "Sarah Mitchell",
    "email": "sarah@x.co",
    "phone": "+1 (415) 555-0142",
    "message": "Furnace died.",
}
WHATSAPP = {"from": "14155550142", "profile_name": "Sarah M", "text": "call me today"}
SCORE = {"category": "hot", "confidence": 0.9, "reasoning": "Urgent."}
DRAFT = {"subject": "Re: furnace", "body": "We can visit this week."}


def make(llm=None):
    repo = InMemoryLeadRepository()
    llm = llm or FakeLLM(score=SCORE, draft=DRAFT)
    sender = FakeSender()
    return TestClient(create_app(repo=repo, llm=llm, crm=FakeCrm(), sender=sender)), repo


def replies(repo, lead_id):
    """Every outcome of delivering a reply: sent, failed or logged."""
    return [e for e in repo.events_for(lead_id) if e.type.startswith("reply_")]


def test_webhook_creates_a_pending_draft_and_sends_nothing():
    client, repo = make()
    body = client.post("/webhooks/web-form", json=FORM).json()
    assert body["draft"]["status"] == "pending"
    assert body["draft"]["subject"] == "Re: furnace"
    inbox = client.get("/drafts", params={"status": "pending"}).json()
    assert [d["id"] for d in inbox] == [body["draft"]["id"]]
    assert inbox[0]["lead_name"] == "Sarah Mitchell"
    assert inbox[0]["category"] == "hot" and inbox[0]["reasoning"] == "Urgent."
    assert replies(repo, body["lead_id"]) == []  # nothing "sent" yet


def test_approving_a_web_form_draft_marks_it_approved_and_logs_the_reply():
    client, repo = make()
    body = client.post("/webhooks/web-form", json=FORM).json()
    resp = client.post(f"/drafts/{body['draft']['id']}/approve")
    assert resp.status_code == 200
    assert resp.json()["draft"]["status"] == "approved"
    (event,) = replies(repo, body["lead_id"])
    assert event.type == "reply_logged"
    assert event.payload == {
        "draft_id": body["draft"]["id"],
        "channel": "web_form",
        "to": "sarah@x.co",
        "subject": "Re: furnace",
        "body": "We can visit this week.",
        "reason": "email is not connected, the reply is logged only",
    }
    assert resp.json()["reply"] == {"status": "logged", **event.payload}


def test_reply_goes_out_on_the_channel_the_lead_last_used():
    client, repo = make()
    client.post("/webhooks/web-form", json=FORM)
    body = client.post("/webhooks/whatsapp", json=WHATSAPP).json()
    client.post(f"/drafts/{body['draft']['id']}/approve")
    (event,) = replies(repo, body["lead_id"])
    assert event.type == "reply_sent" and event.payload["channel"] == "whatsapp"
    assert event.payload["to"] == "•••• 0142"


def test_rejecting_marks_it_rejected_and_sends_nothing():
    client, repo = make()
    body = client.post("/webhooks/web-form", json=FORM).json()
    resp = client.post(f"/drafts/{body['draft']['id']}/reject")
    assert resp.json()["draft"]["status"] == "rejected"
    assert replies(repo, body["lead_id"]) == []
    assert client.get("/drafts", params={"status": "pending"}).json() == []


def test_a_decided_draft_cannot_be_decided_again():
    client, repo = make()
    body = client.post("/webhooks/web-form", json=FORM).json()
    draft_id = body["draft"]["id"]
    client.post(f"/drafts/{draft_id}/approve")
    assert client.post(f"/drafts/{draft_id}/approve").status_code == 409
    assert client.post(f"/drafts/{draft_id}/reject").status_code == 409
    assert len(replies(repo, body["lead_id"])) == 1  # sent once, not twice


def test_unknown_draft_is_a_404():
    client, _ = make()
    unknown = "00000000-0000-0000-0000-000000000000"
    assert client.get(f"/drafts/{unknown}").status_code == 404
    assert client.post(f"/drafts/{unknown}/approve").status_code == 404
    assert client.post(f"/drafts/{unknown}/reject").status_code == 404


def test_a_newer_draft_supersedes_the_old_pending_one():
    client, repo = make()
    first = client.post("/webhooks/web-form", json=FORM).json()
    second = client.post("/webhooks/whatsapp", json=WHATSAPP).json()
    assert second["lead_id"] == first["lead_id"]
    assert client.get(f"/drafts/{first['draft']['id']}").json()["status"] == "superseded"
    pending = client.get("/drafts", params={"status": "pending"}).json()
    assert [d["id"] for d in pending] == [second["draft"]["id"]]
    assert client.post(f"/drafts/{first['draft']['id']}/approve").status_code == 409


def test_draft_failure_keeps_the_lead_and_the_score():
    llm = FakeLLM(score=SCORE, draft=LLMRefusal("no"))
    client, repo = make(llm)
    resp = client.post("/webhooks/web-form", json=FORM)
    body = resp.json()
    assert resp.status_code == 201
    assert body["score"]["category"] == "hot"
    assert body["draft"] is None and "refused" in body["draft_error"]
    assert client.get("/drafts").json() == []


def test_no_draft_when_scoring_failed():
    client, _ = make(FakeLLM(score=LLMRefusal("no"), draft=DRAFT))
    body = client.post("/webhooks/web-form", json=FORM).json()
    assert body["score"] is None and body["draft"] is None


def test_status_filter_rejects_unknown_values():
    client, _ = make()
    assert client.get("/drafts", params={"status": "bogus"}).status_code == 422


def test_inbox_items_carry_the_score_confidence():
    client, _ = make()
    client.post("/webhooks/web-form", json=FORM)
    (item,) = client.get("/drafts", params={"status": "pending"}).json()
    assert item["confidence"] == 0.9


def test_the_browser_ui_origin_is_allowed_by_cors():
    client, _ = make()
    resp = client.get("/drafts", headers={"Origin": "http://localhost:3000"})
    assert resp.headers["access-control-allow-origin"] == "http://localhost:3000"
    other = client.get("/drafts", headers={"Origin": "http://evil.example"})
    assert "access-control-allow-origin" not in other.headers


def test_a_separate_drafting_model_writes_the_draft_and_is_traced():
    repo = InMemoryLeadRepository()
    scorer = FakeLLM(score=SCORE, draft=DRAFT)
    writer = FakeLLM(draft={"subject": "From the writer", "body": "Written by the other model."})
    writer.model = "fake-writer"
    client = TestClient(create_app(repo=repo, llm=scorer, crm=FakeCrm(), draft_llm=writer))
    body = client.post("/webhooks/web-form", json=FORM).json()
    assert body["draft"]["subject"] == "From the writer"
    assert len(scorer.json_calls) == 1 and len(writer.json_calls) == 1
    drafted = [e for e in repo.events_for(body["lead_id"]) if e.type == "drafted"]
    assert drafted[0].payload["model"] == "fake-writer"
