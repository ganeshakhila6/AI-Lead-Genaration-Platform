"""Send reviewed, approved-template WhatsApp messages through Meta Cloud API."""

import json
import re
from datetime import datetime, timezone
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


TRUE_VALUES = {"true", "yes", "1"}
E164_PATTERN = re.compile(r"^\+[1-9]\d{7,14}$")
GRAPH_VERSION_PATTERN = re.compile(r"^v\d+\.\d+$")


class WhatsAppAgentError(Exception):
    """Raised for invalid WhatsApp inputs or Meta provider errors."""

    def __init__(self, message, may_have_been_sent=False):
        super().__init__(message)
        self.may_have_been_sent = may_have_been_sent


def _is_true(value):
    return str(value or "").strip().lower() in TRUE_VALUES


def validate_recipient(lead):
    if _is_true(lead.get("unsubscribed")) or _is_true(lead.get("do_not_contact")):
        raise WhatsAppAgentError("This lead is suppressed from contact.")
    if not _is_true(lead.get("whatsapp_opt_in")):
        raise WhatsAppAgentError("This lead has no recorded WhatsApp opt-in.")
    if not (lead.get("whatsapp_consent_evidence") or "").strip():
        raise WhatsAppAgentError("WhatsApp opt-in evidence is required.")

    timestamp = (lead.get("whatsapp_consent_timestamp") or "").strip()
    if not timestamp:
        raise WhatsAppAgentError("A WhatsApp opt-in timestamp is required.")
    try:
        parsed_timestamp = datetime.fromisoformat(
            timestamp.replace("Z", "+00:00")
        )
    except ValueError as error:
        raise WhatsAppAgentError("The WhatsApp opt-in timestamp is invalid.") from error
    if parsed_timestamp.tzinfo is None or parsed_timestamp.utcoffset() is None:
        raise WhatsAppAgentError(
            "The WhatsApp opt-in timestamp must include a timezone."
        )
    if parsed_timestamp.astimezone(timezone.utc) > datetime.now(timezone.utc):
        raise WhatsAppAgentError("The WhatsApp opt-in timestamp cannot be in the future.")

    phone = (lead.get("whatsapp_phone") or "").strip()
    if not E164_PATTERN.fullmatch(phone):
        raise WhatsAppAgentError(
            "A single WhatsApp number in international E.164 format is required."
        )
    return phone


def template_preview(body_template, contact_name, company_name):
    if "{{1}}" not in body_template or "{{2}}" not in body_template:
        raise WhatsAppAgentError(
            "The approved WhatsApp template preview must contain {{1}} and {{2}}."
        )
    return (
        body_template.replace("{{1}}", (contact_name or "").strip() or "there")
        .replace("{{2}}", (company_name or "").strip() or "your company")
    )


def configuration_ready():
    import os

    return all(
        os.getenv(key, "").strip()
        for key in (
            "WHATSAPP_ACCESS_TOKEN",
            "WHATSAPP_PHONE_NUMBER_ID",
            "WHATSAPP_TEMPLATE_NAME",
            "WHATSAPP_TEMPLATE_LANGUAGE",
            "WHATSAPP_TEMPLATE_BODY",
            "WHATSAPP_GRAPH_API_VERSION",
        )
    ) and bool(
        GRAPH_VERSION_PATTERN.fullmatch(
            os.getenv("WHATSAPP_GRAPH_API_VERSION", "").strip()
        )
    )


def send_template_message(
    access_token,
    phone_number_id,
    graph_api_version,
    recipient_phone,
    template_name,
    template_language,
    contact_name,
    company_name,
):
    if not GRAPH_VERSION_PATTERN.fullmatch(graph_api_version or ""):
        raise WhatsAppAgentError("WHATSAPP_GRAPH_API_VERSION is invalid.")
    if not E164_PATTERN.fullmatch(recipient_phone or ""):
        raise WhatsAppAgentError(
            "A single WhatsApp number in international E.164 format is required."
        )

    payload = {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": recipient_phone[1:],
        "type": "template",
        "template": {
            "name": template_name,
            "language": {"code": template_language},
            "components": [
                {
                    "type": "body",
                    "parameters": [
                        {
                            "type": "text",
                            "text": (contact_name or "").strip() or "there",
                        },
                        {
                            "type": "text",
                            "text": (company_name or "").strip() or "your company",
                        },
                    ],
                }
            ],
        },
    }
    request = Request(
        f"https://graph.facebook.com/{graph_api_version}/{phone_number_id}/messages",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urlopen(request, timeout=30) as response:
            response_body = response.read().decode("utf-8")
    except HTTPError as error:
        response_body = error.read().decode("utf-8", errors="replace")
        try:
            provider_error = json.loads(response_body).get("error", {}).get("message")
        except (json.JSONDecodeError, AttributeError):
            provider_error = ""
        detail = provider_error or f"Meta WhatsApp API returned HTTP {error.code}."
        raise WhatsAppAgentError(
            detail, may_have_been_sent=error.code >= 500
        ) from error
    except TimeoutError as error:
        raise WhatsAppAgentError(
            "The Meta WhatsApp API request timed out; delivery outcome is uncertain.",
            may_have_been_sent=True,
        ) from error
    except URLError as error:
        raise WhatsAppAgentError(
            f"Could not confirm delivery with Meta WhatsApp API: {error.reason}",
            may_have_been_sent=True,
        ) from error

    try:
        result = json.loads(response_body)
    except json.JSONDecodeError as error:
        raise WhatsAppAgentError(
            "Meta WhatsApp API returned an invalid response; delivery outcome is uncertain.",
            may_have_been_sent=True,
        ) from error
    if not isinstance(result, dict):
        raise WhatsAppAgentError(
            "Meta WhatsApp API returned an invalid response; delivery outcome is uncertain.",
            may_have_been_sent=True,
        )

    messages = result.get("messages") or []
    message_id = messages[0].get("id") if messages else None
    if not message_id:
        raise WhatsAppAgentError(
            "Meta WhatsApp API did not return a message ID; delivery outcome is uncertain.",
            may_have_been_sent=True,
        )
    return message_id
