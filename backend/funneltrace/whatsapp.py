"""WhatsApp Cloud API: inbound webhook parsing and signature check, and the outbound sender.

Payload and error shapes follow Meta's documentation as understood when this was written;
the fixtures in tests/fixtures/whatsapp must be replaced with a real captured delivery
(numbers removed) once one is available.
"""
import hashlib
import hmac
from dataclasses import dataclass

import httpx

from funneltrace.intake import InboundLead, normalize_whatsapp
from funneltrace.interfaces import SendError, SendResult

GRAPH_URL = "https://graph.facebook.com"
DEFAULT_API_VERSION = "v21.0"

# Graph error code -> kind. Anything else is "other".
_ERROR_KINDS = {
    131030: "recipient_not_allowed",  # number not on the test number's allowed list
    131047: "window_expired",  # free-form text outside the 24 hour customer window
    190: "auth",  # access token invalid or expired
    4: "rate_limit",
    80007: "rate_limit",
    130429: "rate_limit",
}


def verify_signature(app_secret: str, raw_body: bytes, header: str | None) -> bool:
    """X-Hub-Signature-256 is "sha256=" + hex HMAC-SHA256 of the raw request body."""
    if not app_secret or not header or not header.startswith("sha256="):
        return False
    expected = hmac.new(app_secret.encode(), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header[len("sha256=") :])


def mask_phone(number: str | None) -> str:
    """Keep only the last four digits, so no full number reaches a screen or a trace."""
    digits = "".join(c for c in (number or "") if c.isdigit())
    if not digits:
        return ""
    return "•••• " + digits[-4:] if len(digits) > 4 else "••••"


@dataclass(frozen=True)
class CloudMessage:
    wa_message_id: str
    sender: str  # the lead's number, digits
    profile_name: str
    type: str
    text: str | None  # None for anything that is not a text message

    def to_inbound(self) -> InboundLead:
        return normalize_whatsapp(
            {"from": self.sender, "profile_name": self.profile_name, "text": self.text},
            external_id=self.wa_message_id,
        )


def _dicts(value) -> list[dict]:
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def parse_cloud_payload(payload) -> list[CloudMessage]:
    """Every inbound message in a delivery (entry -> changes -> value -> messages).

    Status updates carry no messages and yield nothing. Unexpected shapes yield nothing rather
    than raising, so a malformed delivery is acknowledged instead of retried forever."""
    if not isinstance(payload, dict):
        return []
    found: list[CloudMessage] = []
    for entry in _dicts(payload.get("entry")):
        for change in _dicts(entry.get("changes")):
            value = change.get("value")
            if not isinstance(value, dict):
                continue
            names = {
                str(c.get("wa_id")): str((c.get("profile") or {}).get("name") or "")
                for c in _dicts(value.get("contacts"))
            }
            for message in _dicts(value.get("messages")):
                sender = str(message.get("from") or "")
                kind = str(message.get("type") or "")
                body = (message.get("text") or {}).get("body") if kind == "text" else None
                found.append(
                    CloudMessage(
                        wa_message_id=str(message.get("id") or ""),
                        sender=sender,
                        profile_name=names.get(sender, ""),
                        type=kind,
                        text=str(body) if body else None,
                    )
                )
    return found


class WhatsAppCloudSender:
    """Free-form text replies through the Cloud API. Only valid inside the 24 hour window and
    only to numbers the test number may message; Meta's refusals come back as SendError."""

    name = "whatsapp"

    def __init__(
        self,
        access_token: str,
        phone_number_id: str,
        api_version: str = DEFAULT_API_VERSION,
        client: httpx.Client | None = None,
    ) -> None:
        if not access_token or not phone_number_id:
            raise SendError(
                "not_configured", "WhatsApp access token and phone number id are required"
            )
        self._token = access_token
        self._url = f"{GRAPH_URL}/{api_version}/{phone_number_id}/messages"
        self._client = client or httpx.Client(timeout=15)

    def send_text(self, to: str, body: str) -> SendResult:
        try:
            response = self._client.post(
                self._url,
                headers={"Authorization": f"Bearer {self._token}"},
                json={
                    "messaging_product": "whatsapp",
                    "to": to,
                    "type": "text",
                    "text": {"body": body},
                },
            )
        except httpx.HTTPError as exc:
            raise SendError("other", f"WhatsApp request failed: {exc}") from exc
        if response.is_success:
            try:
                return SendResult(response.json()["messages"][0]["id"])
            except (ValueError, KeyError, IndexError, TypeError) as exc:
                raise SendError(
                    "other", "WhatsApp accepted the message but returned no id"
                ) from exc
        try:
            error = response.json()["error"]
            code, detail = error.get("code"), str(error.get("message") or response.text)
        except (ValueError, KeyError, TypeError, AttributeError):
            code, detail = None, f"WhatsApp {response.status_code}: {response.text[:200]}"
        raise SendError(_ERROR_KINDS.get(code, "other"), detail)
