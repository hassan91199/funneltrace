import json
import logging
import os
import uuid
from datetime import UTC, datetime, timedelta
from typing import Literal

from fastapi import BackgroundTasks, FastAPI, Header, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import PlainTextResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from funneltrace.config import Settings, WhatsAppSettings, load_env
from funneltrace.crm import LIFECYCLE_STAGE, HubSpotCrm
from funneltrace.drafting import DraftingError, draft_followup
from funneltrace.intake import InboundLead, normalize_web_form, normalize_whatsapp
from funneltrace.interfaces import CrmError, CrmSync, LeadLLM, MessageSender, SendError
from funneltrace.openai_llm import OpenAILLM
from funneltrace.repository import Draft, LeadRepository, PgLeadRepository
from funneltrace.scoring import ScoringError, score_lead
from funneltrace.trace import stream_events
from funneltrace.whatsapp import (
    WhatsAppCloudSender,
    mask_phone,
    parse_cloud_payload,
    verify_signature,
)

logger = logging.getLogger("funneltrace.outbound")

# Meta only allows free-form text within 24 hours of the lead's last message to us.
WHATSAPP_WINDOW = timedelta(hours=24)

DraftStatus = Literal["pending", "approved", "rejected", "superseded"]


def draft_json(draft: Draft) -> dict:
    return {
        "id": draft.draft_id,
        "lead_id": draft.lead_id,
        "lead_name": draft.lead_name,
        "category": draft.category,
        "reasoning": draft.reasoning,
        "confidence": draft.confidence,
        "subject": draft.subject,
        "body": draft.body,
        "status": draft.status,
        "created_at": draft.created_at.isoformat(),
        "decided_at": draft.decided_at.isoformat() if draft.decided_at else None,
    }


class WebFormPayload(BaseModel):
    name: str
    email: str = ""
    phone: str = ""
    message: str


class WhatsAppPayload(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    from_: str = Field(alias="from")
    profile_name: str = ""
    text: str


def create_app(
    repo: LeadRepository | None = None,
    llm: LeadLLM | None = None,
    crm: CrmSync | None = None,
    draft_llm: LeadLLM | None = None,
    sender: MessageSender | None = None,
    whatsapp: WhatsAppSettings | None = None,
) -> FastAPI:
    app = FastAPI(title="FunnelTrace")
    load_env()
    origins = os.environ.get("FRONTEND_ORIGINS", "http://localhost:3000").split(",")
    app.add_middleware(
        CORSMiddleware, allow_origins=[o.strip() for o in origins], allow_methods=["*"]
    )
    # An injected model (the tests, the eval) writes drafts too unless told otherwise.
    holder: dict = {
        "repo": repo,
        "llm": llm,
        "crm": crm,
        "draft_llm": draft_llm or llm,
        "sender": sender,
        "whatsapp": whatsapp,
    }

    def get_repo() -> LeadRepository:
        # Built on first use so importing the app never needs a database.
        if holder["repo"] is None:
            load_env()
            holder["repo"] = PgLeadRepository(Settings.from_env().database_url)
        return holder["repo"]

    def get_llm() -> LeadLLM:
        if holder["llm"] is None:
            load_env()
            settings = Settings.from_env()
            holder["llm"] = OpenAILLM(settings.openai_api_key, settings.openai_model)
        return holder["llm"]

    def get_draft_llm() -> LeadLLM:
        """The model that writes replies: its own one if configured, else the scoring model."""
        if holder["draft_llm"] is None:
            load_env()
            settings = Settings.from_env()
            if settings.openai_draft_model == settings.openai_model:
                holder["draft_llm"] = get_llm()
            else:
                holder["draft_llm"] = OpenAILLM(
                    settings.openai_api_key, settings.openai_draft_model
                )
        return holder["draft_llm"]

    def get_crm() -> CrmSync:
        # A missing token surfaces as a recorded sync failure, not a startup error.
        if holder["crm"] is None:
            load_env()
            holder["crm"] = HubSpotCrm(os.environ.get("HUBSPOT_ACCESS_TOKEN", ""))
        return holder["crm"]

    def get_whatsapp() -> WhatsAppSettings:
        if holder["whatsapp"] is None:
            load_env()
            holder["whatsapp"] = WhatsAppSettings.from_env()
        return holder["whatsapp"]

    def get_sender() -> MessageSender:
        # Missing credentials raise SendError("not_configured"), which the trace records.
        if holder["sender"] is None:
            settings = get_whatsapp()
            holder["sender"] = WhatsAppCloudSender(
                settings.access_token, settings.phone_number_id, settings.api_version
            )
        return holder["sender"]

    def triage(lead_id: str) -> dict:
        """Score the lead, then draft a reply held for approval. A failure in either step
        must not lose the lead (already stored), so errors are reported, not raised."""
        repo = get_repo()
        try:
            llm = get_llm()
            context = repo.get_context(lead_id)
            result = score_lead(llm, context.name, context.messages)
        except ScoringError as exc:
            repo.log_event(lead_id, "score_failed", {"error": str(exc)})
            return {"score": None, "score_error": str(exc), "draft": None}
        scoring_id = repo.add_score(lead_id, result, llm.model)
        repo.log_event(
            lead_id,
            "scored",
            {
                "category": result.category,
                "confidence": result.confidence,
                "reasoning": result.reasoning,
                "model": llm.model,
            },
        )
        out: dict = {
            "score": {
                "category": result.category,
                "confidence": result.confidence,
                "reasoning": result.reasoning,
            }
        }
        try:
            writer = get_draft_llm()
            content = draft_followup(writer, context.name, result, context.messages)
        except DraftingError as exc:
            repo.log_event(lead_id, "draft_failed", {"error": str(exc)})
            return {**out, "draft": None, "draft_error": str(exc)}
        draft = repo.add_draft(lead_id, scoring_id, content.subject, content.body)
        repo.log_event(
            lead_id,
            "drafted",
            {
                "draft_id": draft.draft_id,
                "subject": draft.subject,
                "category": result.category,
                "model": writer.model,
            },
        )
        return {**out, "draft": draft_json(draft)}

    def store(inbound: InboundLead) -> dict:
        repo = get_repo()
        stored = repo.add_lead(inbound)
        repo.log_event(
            stored.lead_id,
            "lead_received",
            {
                "channel": inbound.channel,
                "name": inbound.name,
                "message_id": stored.message_id,
                "message": inbound.message,
            },
        )
        repo.log_event(
            stored.lead_id,
            "dedup_decision",
            {"is_new": stored.is_new, "match_reason": stored.match_reason},
        )
        return {
            "lead_id": stored.lead_id,
            "message_id": stored.message_id,
            "is_new": stored.is_new,
            "match_reason": stored.match_reason,
            **triage(stored.lead_id),
        }

    def reply(draft: Draft) -> dict:
        """Deliver an approved draft where the lead last wrote, and trace what happened.

        WhatsApp is really sent (inside the 24 hour window, to allowed numbers); the web form has
        no email integration behind it, so that reply is logged and says so. A failed send never
        undoes the approval: it is traced with its reason and the CRM sync still runs."""
        repo = get_repo()
        context = repo.get_context(draft.lead_id)
        channel = context.messages[-1][0]
        if channel != "whatsapp" or not context.phone:
            payload = {
                "draft_id": draft.draft_id,
                "channel": channel,
                "to": context.email or context.phone,
                "subject": draft.subject,
                "body": draft.body,
                "reason": "email is not connected, the reply is logged only",
            }
            repo.log_event(draft.lead_id, "reply_logged", payload)
            logger.info("reply logged, not sent: %s", payload)
            return {"status": "logged", **payload}
        base = {"draft_id": draft.draft_id, "channel": "whatsapp", "to": mask_phone(context.phone)}
        try:
            last = repo.last_inbound_at(draft.lead_id, "whatsapp")
            if last is None or datetime.now(UTC) - last > WHATSAPP_WINDOW:
                raise SendError(
                    "window_expired",
                    "the lead's last WhatsApp message is more than 24 hours old; free-form "
                    "replies are only allowed inside that window",
                )
            result = get_sender().send_text(context.phone, draft.body)
        except SendError as exc:
            failed = {**base, "kind": exc.kind, "error": str(exc)}
            repo.log_event(draft.lead_id, "reply_failed", failed)
            logger.warning("whatsapp reply failed (%s): %s", exc.kind, exc)
            return {"status": "failed", **failed}
        sent = {**base, "message_id": result.message_id}
        repo.log_event(draft.lead_id, "reply_sent", sent)
        return {"status": "sent", **sent}

    def sync_to_crm(draft: Draft) -> dict:
        """Push the approved lead to the CRM. The approval stands even if this fails: the
        outcome is recorded and traced so it is visible, never silently dropped."""
        repo = get_repo()
        lead_id = draft.lead_id
        try:
            crm = get_crm()
        except CrmError as exc:
            crm, crm_name, error = None, "hubspot", str(exc)
        else:
            crm_name, error = crm.name, None
        if crm is not None:
            context = repo.get_context(lead_id)
            category = repo.scores_for(lead_id)[-1].category
            contact = {
                "name": context.name,
                "email": context.email,
                "phone": context.phone,
                "lifecycle_stage": LIFECYCLE_STAGE[category],
            }
            previous = [r for r in repo.crm_syncs_for(lead_id) if r.status == "synced"]
            if previous:
                contact["external_id"] = previous[-1].external_id
            try:
                result = crm.upsert_contact(contact)
            except CrmError as exc:
                error = str(exc)
        if error is not None:
            repo.add_crm_sync(lead_id, draft.draft_id, crm_name, "failed", error=error)
            repo.log_event(lead_id, "crm_failed", {"crm": crm_name, "error": error})
            return {"crm": crm_name, "status": "failed", "error": error}
        outcome = {
            "crm": crm_name,
            "status": "synced",
            "action": result.action,
            "external_id": result.external_id,
        }
        repo.add_crm_sync(
            lead_id, draft.draft_id, crm_name, "synced", result.external_id, result.action
        )
        repo.log_event(
            lead_id, "crm_synced", {**outcome, "lifecycle_stage": contact["lifecycle_stage"]}
        )
        return outcome

    def decide(draft_id: str, status: str) -> dict:
        repo = get_repo()
        try:
            uuid.UUID(draft_id)
        except ValueError:
            raise HTTPException(status_code=404, detail="draft not found") from None
        if repo.get_draft(draft_id) is None:
            raise HTTPException(status_code=404, detail="draft not found")
        draft = repo.decide_draft(draft_id, status)
        if draft is None:
            raise HTTPException(status_code=409, detail="draft is already decided")
        out: dict = {"draft": draft_json(draft)}
        repo.log_event(draft.lead_id, f"draft_{status}", {"draft_id": draft.draft_id})
        if status == "approved":
            out["reply"] = reply(draft)
            out["crm"] = sync_to_crm(draft)
        return out

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok"}

    @app.post("/webhooks/web-form", status_code=201)
    def web_form(payload: WebFormPayload) -> dict:
        try:
            inbound = normalize_web_form(payload.model_dump())
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return store(inbound)

    @app.post("/webhooks/whatsapp", status_code=201)
    def whatsapp(payload: WhatsAppPayload) -> dict:
        try:
            inbound = normalize_whatsapp(payload.model_dump(by_alias=True))
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return store(inbound)

    @app.get("/webhooks/whatsapp/cloud")
    def whatsapp_verify(
        mode: str | None = Query(default=None, alias="hub.mode"),
        verify_token: str | None = Query(default=None, alias="hub.verify_token"),
        challenge: str | None = Query(default=None, alias="hub.challenge"),
    ) -> PlainTextResponse:
        """Meta's subscription handshake: echo the challenge if the token is ours."""
        settings = get_whatsapp()
        if (
            not settings.verify_token
            or mode != "subscribe"
            or verify_token != settings.verify_token
            or challenge is None
        ):
            raise HTTPException(status_code=403, detail="verification failed")
        return PlainTextResponse(challenge)

    def process_cloud_messages(messages: list) -> None:
        repo = get_repo()
        for message in messages:
            try:
                if message.text is None:
                    repo.log_event(
                        None,
                        "message_ignored",
                        {
                            "channel": "whatsapp",
                            "type": message.type,
                            "reason": "only text messages are handled",
                        },
                    )
                elif not repo.seen_external_id(message.wa_message_id):
                    store(message.to_inbound())
            except Exception:  # one bad message must not drop the rest of the delivery
                logger.exception(
                    "whatsapp message %s could not be processed", message.wa_message_id
                )

    @app.post("/webhooks/whatsapp/cloud")
    async def whatsapp_cloud(request: Request, background: BackgroundTasks) -> dict:
        """Meta's delivery. Checked against the raw body first, acknowledged at once, and worked
        on afterwards: scoring takes seconds and Meta retries a slow acknowledgement."""
        raw = await request.body()
        signature = request.headers.get("x-hub-signature-256")
        if not verify_signature(get_whatsapp().app_secret, raw, signature):
            raise HTTPException(status_code=403, detail="invalid signature")
        try:
            payload = json.loads(raw)
        except ValueError:
            raise HTTPException(status_code=400, detail="body is not JSON") from None
        messages = parse_cloud_payload(payload)
        background.add_task(process_cloud_messages, messages)
        return {"received": len(messages)}

    @app.get("/drafts")
    def list_drafts(status: DraftStatus | None = None) -> list[dict]:
        return [draft_json(d) for d in get_repo().list_drafts(status)]

    @app.get("/drafts/{draft_id}")
    def get_draft(draft_id: str) -> dict:
        try:
            uuid.UUID(draft_id)
        except ValueError:
            raise HTTPException(status_code=404, detail="draft not found") from None
        draft = get_repo().get_draft(draft_id)
        if draft is None:
            raise HTTPException(status_code=404, detail="draft not found")
        return draft_json(draft)

    @app.post("/drafts/{draft_id}/approve")
    def approve(draft_id: str) -> dict:
        return decide(draft_id, "approved")

    @app.post("/drafts/{draft_id}/reject")
    def reject(draft_id: str) -> dict:
        return decide(draft_id, "rejected")

    @app.get("/events")
    def events(
        lead_id: str | None = None,
        after: int = 0,
        follow: bool = True,
        last_event_id: str | None = Header(default=None),
    ) -> StreamingResponse:
        if lead_id is not None:
            try:
                uuid.UUID(lead_id)
            except ValueError:
                raise HTTPException(status_code=404, detail="lead not found") from None
        if last_event_id and last_event_id.isdigit():
            after = max(after, int(last_event_id))
        stream = stream_events(get_repo(), lead_id, after, follow)
        return StreamingResponse(
            stream,
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    return app


app = create_app()
