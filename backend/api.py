"""Local FastAPI bridge for the lead-generation and email-agent workflows."""

from concurrent.futures import ThreadPoolExecutor
import base64
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import hmac
import io
import json
import logging
import os
from pathlib import Path
import secrets
import threading
import time
import uuid
from urllib.parse import urlsplit


from backend import agent_workflows
from backend.campaign_brief import (
    CampaignBriefError,
    MAX_CAMPAIGN_BRIEF_CHARS,
    extract_campaign_brief,
)
from dotenv import load_dotenv
from fastapi import (
    FastAPI,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from pydantic import BaseModel, Field
from pymongo.errors import ServerSelectionTimeoutError
from starlette.responses import FileResponse, JSONResponse

from backend import email_agent
from backend import whatsapp_agent
from backend.database import (
    close_mongodb_connection,
    connect_to_mongodb,
    get_database,
)
from backend.openai_usage import get_usage, record_usage
from backend.hr_candidate_search import (
    CandidateSearchConfigurationError,
    CandidateSearchProviderError,
    search_candidates,
)


ROOT = Path(__file__).resolve().parent.parent
FRONTEND_DIST = ROOT / "frontend" / "dist"
OUTPUT = ROOT / "data"
LEADS_PATH = OUTPUT / "leads.csv"
LEAD_GROUPS_PATH = OUTPUT / "lead_groups.csv"
LEADS_EXCEL_PATH = OUTPUT / "leads.xlsx"
DRAFTS_PATH = OUTPUT / "email_drafts.csv"
SEND_LOG_PATH = OUTPUT / "email_send_log.csv"
WHATSAPP_DRAFTS_PATH = OUTPUT / "whatsapp_drafts.csv"
WHATSAPP_SEND_LOG_PATH = OUTPUT / "whatsapp_send_log.csv"
REPLY_EVENTS_PATH = OUTPUT / "email_reply_events.csv"
INBOUND_RECEIPTS_PATH = OUTPUT / "email_inbound_receipts.csv"
PROVIDER_EVENTS_PATH = OUTPUT / "brevo_transactional_events.csv"
MAX_IMPORT_BYTES = 10 * 1024 * 1024
MAX_IMPORT_ROWS = 5000
MAX_DISCOVERY_COUNT = 100
MAX_TARGETING_PROMPT_CHARS = 2000
MAX_REFERENCE_TEXT_CHARS = MAX_CAMPAIGN_BRIEF_CHARS
QUALIFIED_LEAD_SCORE = 75
INDIA_TIMEZONE = timezone(timedelta(hours=5, minutes=30))

LEAD_FIELDS = (
    "company_name",
    "company_name_source_url",
    "candidate_id",
    "primary_email",
    "other_emails",
    "email_source_details",
    "contact_name",
    "contact_role",
    "website",
    "domain",
    "location",
    "physical_address",
    "map_place_id",
    "map_cid",
    "map_source_url",
    "map_category",
    "map_rating",
    "map_review_count",
    "lead_source",
    "discovery_sources",
    "source_urls",
    "industry",
    "business_type",
    "lead_score",
    "lead_category",
    "confidence",
    "relevant_products_services",
    "signals_found",
    "potential_use_case",
    "reason",
    "evidence",
    "public_phones",
    "phone_updated",
    "phone_call_feedback",
    "phone_source_details",
    "whatsapp_phone",
    "whatsapp_opt_in",
    "whatsapp_consent_evidence",
    "whatsapp_consent_timestamp",
    "website_status",
    "search_queries",
    "search_keyword",
    "google_description",
    "contact_consent",
    "consent_evidence",
    "consent_timestamp",
    "unsubscribe_url",
    "unsubscribed",
    "do_not_contact",
    "source",
    "campaign_brief",
)
LEAD_GROUP_FIELDS = ("group_id", "name", "lead_ids")
WHATSAPP_DRAFT_FIELDS = (
    "draft_id",
    "primary_email",
    "whatsapp_phone",
    "company_name",
    "contact_name",
    "template_name",
    "template_language",
    "message_preview",
    "approved_to_send",
    "created_at",
)
WHATSAPP_SEND_LOG_FIELDS = (
    "message_id",
    "primary_email",
    "whatsapp_phone",
    "status",
    "sent_at",
    "detail",
)
DRAFT_FIELDS = tuple(
    dict.fromkeys(
        (
            "primary_email",
            *LEAD_FIELDS,
            *email_agent.SENT_LOG_CONTEXT_FIELDS,
            "draft_id",
            "subject",
            "text_content",
            "outreach_type",
            "reply_to_email",
            "approved_to_send",
            "inbound_message_id",
            "in_reply_to_message_id",
        )
    )
)

load_dotenv(ROOT / ".env")

app = FastAPI(title="AI Lead Generation API", version="1.0.0")
allowed_origins = [
    origin.strip()
    for origin in os.getenv(
        "FRONTEND_ORIGINS",
        "http://localhost:5173,http://127.0.0.1:5173",
    ).split(",")
    if origin.strip()
]
public_url = os.getenv("BREVO_WEBHOOK_PUBLIC_URL", "").strip()
public_origin = ""
if public_url:
    parsed_public_url = urlsplit(public_url)
    if parsed_public_url.scheme in {"http", "https"} and parsed_public_url.netloc:
        public_origin = f"{parsed_public_url.scheme}://{parsed_public_url.netloc}"
if public_origin and public_origin not in allowed_origins:
    allowed_origins.append(public_origin)
app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "DELETE"],
    allow_headers=["Content-Type"],
)
app.add_middleware(GZipMiddleware, minimum_size=500)

state_lock = threading.RLock()
job_lock = threading.Lock()
job_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="lead-discovery")
jobs = {}
whatsapp_bulk_job_lock = threading.Lock()
whatsapp_bulk_job_executor = ThreadPoolExecutor(
    max_workers=1, thread_name_prefix="whatsapp-bulk-send"
)
whatsapp_bulk_jobs = {}
group_email_job_lock = threading.Lock()
group_email_executor = ThreadPoolExecutor(
    max_workers=1, thread_name_prefix="group-email-send"
)
group_email_jobs = {}
followup_stop_event = threading.Event()
followup_thread = None
logger = logging.getLogger(__name__)
SESSION_COOKIE_NAME = "lead_generation_session"
SESSION_DURATION_SECONDS = 8 * 60 * 60
_EPHEMERAL_SESSION_SECRET = secrets.token_bytes(32)


class DraftRequest(BaseModel):
    business_requirement: str = Field(min_length=8, max_length=1000)
    outreach_type: str | None = None


class DraftUpdate(BaseModel):
    subject: str = Field(min_length=1, max_length=150)
    body: str = Field(min_length=1, max_length=5000)


class BulkSendRequest(BaseModel):
    confirm: bool
    limit: int = Field(default=20, ge=1, le=20)


class BulkWhatsAppSendRequest(BaseModel):
    confirm: bool


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=254)
    password: str = Field(min_length=1, max_length=1024)


class HRCandidateSearchRequest(BaseModel):
    job_title: str = Field(min_length=1, max_length=150)
    description: str = Field(min_length=1, max_length=12000)
    location: str = Field(default="", max_length=150)
    experience_range: str = Field(
        default="any",
        pattern=r"^(any|0-2|3-5|6-10|10\+)$",
    )
    industry: str = Field(
        default="",
        max_length=40,
        pattern=r"^(|IT & Software|Healthcare|Banking & Finance|Education|Manufacturing|Retail & E-commerce|Telecommunications|Consulting)$",
    )


class LeadContactUpdate(BaseModel):
    phone: str = Field(
        max_length=500,
        pattern=r"^(?:\s*|\s*\+?[0-9().\-\s]*[0-9][0-9().\-\s]*)$",
    )
    phone_call_feedback: str = Field(max_length=2000)


class LeadGroupCreate(BaseModel):
    name: str = Field(min_length=1, max_length=80)


class LeadGroupMembersAdd(BaseModel):
    lead_ids: list[str] = Field(min_length=1, max_length=500)


class LeadGroupEmailSend(BaseModel):
    subject: str = Field(min_length=1, max_length=150)
    body: str = Field(min_length=1, max_length=5000)
    confirm: bool


def _session_secret() -> bytes:
    configured_secret = os.getenv("LOGIN_SESSION_SECRET", "").strip()
    return configured_secret.encode("utf-8") or _EPHEMERAL_SESSION_SECRET


def _create_session_token(username: str) -> str:
    expires_at = int(time.time()) + SESSION_DURATION_SECONDS
    payload = base64.urlsafe_b64encode(
        f"{username}\n{expires_at}".encode("utf-8")
    ).decode("ascii").rstrip("=")
    signature = hmac.new(
        _session_secret(), payload.encode("ascii"), sha256
    ).hexdigest()
    return f"{payload}.{signature}"


def _get_session_username(token: str | None) -> str | None:
    if not token:
        return None

    try:
        payload, signature = token.rsplit(".", 1)
        expected_signature = hmac.new(
            _session_secret(), payload.encode("ascii"), sha256
        ).hexdigest()
        if not hmac.compare_digest(signature, expected_signature):
            return None

        encoded_payload = payload + "=" * (-len(payload) % 4)
        username, expires_at = base64.urlsafe_b64decode(
            encoded_payload
        ).decode("utf-8").rsplit("\n", 1)
        if int(expires_at) <= int(time.time()):
            return None
        return username
    except (ValueError, UnicodeDecodeError):
        return None


def _account_role(username: str | None) -> str | None:
    if username is None:
        return None
    hr_username = os.getenv("HR_DEMO_LOGIN_USERNAME", "").strip()
    return (
        "hr"
        if hr_username
        and username.casefold() == hr_username.casefold()
        else "sales"
    )


@app.middleware("http")
async def require_login(request: Request, call_next):
    path = request.url.path
    public_auth_paths = {
        "/api/auth/login",
        "/api/auth/session",
        "/api/auth/logout",
    }
    if (
        path.startswith("/api/")
        and path not in public_auth_paths
        and request.method != "OPTIONS"
    ):
        username = _get_session_username(
            request.cookies.get(SESSION_COOKIE_NAME)
        )
        if username is None:
            return JSONResponse(
                status_code=401,
                content={"detail": "Sign in to continue."},
            )
        request.state.authenticated_username = username
    return await call_next(request)


@app.post("/api/auth/login")
def login(payload: LoginRequest, request: Request, response: Response):
    configured_accounts = [
        (
            os.getenv("DEMO_LOGIN_USERNAME", "").strip(),
            os.getenv("DEMO_LOGIN_PASSWORD", ""),
        ),
        (
            os.getenv("HR_DEMO_LOGIN_USERNAME", "").strip(),
            os.getenv("HR_DEMO_LOGIN_PASSWORD", ""),
        ),
    ]
    configured_accounts = [
        (username, password)
        for username, password in configured_accounts
        if username and password
    ]
    if not configured_accounts:
        raise HTTPException(
            status_code=503,
            detail=(
                "Demo login is not configured. Set a demo username and password "
                "in the backend .env file."
            ),
        )

    authenticated_username = None
    for configured_username, configured_password in configured_accounts:
        username_matches = hmac.compare_digest(
            payload.username.strip().casefold().encode("utf-8"),
            configured_username.casefold().encode("utf-8"),
        )
        password_matches = hmac.compare_digest(
            payload.password.encode("utf-8"),
            configured_password.encode("utf-8"),
        )
        if username_matches & password_matches:
            authenticated_username = configured_username

    if authenticated_username is None:
        raise HTTPException(status_code=401, detail="Invalid username or password.")

    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=_create_session_token(authenticated_username),
        max_age=SESSION_DURATION_SECONDS,
        httponly=True,
        secure=request.url.scheme == "https",
        samesite="strict",
        path="/",
    )
    return {
        "authenticated": True,
        "username": authenticated_username,
        "role": _account_role(authenticated_username),
    }


@app.get("/api/auth/session")
def auth_session(request: Request):
    username = _get_session_username(
        request.cookies.get(SESSION_COOKIE_NAME)
    )
    return {
        "authenticated": username is not None,
        "username": username,
        "role": _account_role(username),
    }


@app.post("/api/hr/candidate-search")
def hr_candidate_search(payload: HRCandidateSearchRequest, request: Request):
    if _account_role(request.state.authenticated_username) != "hr":
        raise HTTPException(
            status_code=403,
            detail="Candidate search is available to HR accounts only.",
        )

    description = f"Job title: {payload.job_title}\n\n{payload.description}"
    try:
        return search_candidates(
            description,
            location=payload.location,
            experience_range=payload.experience_range,
            industry=payload.industry,
        )
    except CandidateSearchConfigurationError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except CandidateSearchProviderError as error:
        raise HTTPException(status_code=502, detail=str(error)) from error


@app.post("/api/auth/logout")
def logout(request: Request, response: Response):
    response.delete_cookie(
        key=SESSION_COOKIE_NAME,
        httponly=True,
        secure=request.url.scheme == "https",
        samesite="strict",
        path="/",
    )
    return {"authenticated": False}


def _read_rows(path):
    return email_agent.read_csv(path) if path.exists() else []


def _write_rows(path, rows, fields):
    email_agent.write_csv(path, rows, fields)


def _whatsapp_contact_already_sent(send_log, lead, phone):
    return any(
        (
            _contact_key(row.get("primary_email"))
            == _contact_key(lead.get("primary_email"))
            or row.get("whatsapp_phone") == phone
        )
        and row.get("status") in {"attempted", "sent", "delivered"}
        for row in send_log
    )


def _advance_whatsapp_bulk_job(job_id, **updates):
    with whatsapp_bulk_job_lock:
        job = whatsapp_bulk_jobs.get(job_id)
        if job is not None:
            for key in ("processed", "sent", "skipped", "failed", "uncertain"):
                job[key] += updates.pop(f"{key}_delta", 0)
            job.update(updates)


def _complete_whatsapp_bulk_job(job_id, future):
    error = future.exception()
    if error is not None:
        _advance_whatsapp_bulk_job(
            job_id,
            status="failed",
            completed_at=datetime.now(timezone.utc).isoformat(),
            message=f"WhatsApp bulk send stopped due to a backend error: {error}",
        )


def _run_whatsapp_bulk_send(job_id, recipient_emails):
    for recipient_email in recipient_emails:
        outcome = "skipped"
        with state_lock:
            lead = next(
                (
                    row
                    for row in _read_rows(LEADS_PATH)
                    if _contact_key(row.get("primary_email"))
                    == _contact_key(recipient_email)
                ),
                None,
            )
            if lead:
                try:
                    phone = whatsapp_agent.validate_recipient(lead)
                    whatsapp_agent.template_preview(
                        os.getenv("WHATSAPP_TEMPLATE_BODY", ""),
                        lead.get("contact_name", ""),
                        lead.get("company_name", ""),
                    )
                except whatsapp_agent.WhatsAppAgentError:
                    lead = None

            if lead:
                send_log = _read_rows(WHATSAPP_SEND_LOG_PATH)
                if not _whatsapp_contact_already_sent(send_log, lead, phone):
                    attempt = {
                        "message_id": "",
                        "primary_email": lead.get("primary_email", ""),
                        "whatsapp_phone": phone,
                        "status": "attempted",
                        "sent_at": datetime.now(timezone.utc).isoformat(),
                        "detail": "",
                    }
                    send_log.append(attempt)
                    _write_rows(
                        WHATSAPP_SEND_LOG_PATH,
                        send_log,
                        WHATSAPP_SEND_LOG_FIELDS,
                    )
                    try:
                        message_id = whatsapp_agent.send_template_message(
                            os.getenv("WHATSAPP_ACCESS_TOKEN", "").strip(),
                            os.getenv("WHATSAPP_PHONE_NUMBER_ID", "").strip(),
                            os.getenv("WHATSAPP_GRAPH_API_VERSION", "").strip(),
                            phone,
                            os.getenv("WHATSAPP_TEMPLATE_NAME", "").strip(),
                            os.getenv("WHATSAPP_TEMPLATE_LANGUAGE", "").strip(),
                            lead.get("contact_name", ""),
                            lead.get("company_name", ""),
                        )
                    except whatsapp_agent.WhatsAppAgentError as error:
                        attempt["status"] = (
                            "attempted" if error.may_have_been_sent else "failed"
                        )
                        attempt["detail"] = str(error)
                        _write_rows(
                            WHATSAPP_SEND_LOG_PATH,
                            send_log,
                            WHATSAPP_SEND_LOG_FIELDS,
                        )
                        _advance_whatsapp_bulk_job(
                            job_id,
                            processed_delta=1,
                            failed_delta=1,
                            uncertain_delta=int(error.may_have_been_sent),
                            status="stopped",
                            completed_at=datetime.now(timezone.utc).isoformat(),
                            message=(
                                "Bulk send stopped after a provider error. "
                                f"{error}"
                            ),
                        )
                        return
                    attempt["message_id"] = message_id
                    attempt["status"] = "sent"
                    _write_rows(
                        WHATSAPP_SEND_LOG_PATH,
                        send_log,
                        WHATSAPP_SEND_LOG_FIELDS,
                    )
                    outcome = "sent"

        _advance_whatsapp_bulk_job(
            job_id,
            processed_delta=1,
            sent_delta=int(outcome == "sent"),
            skipped_delta=int(outcome == "skipped"),
        )

    _advance_whatsapp_bulk_job(
        job_id,
        status="completed",
        completed_at=datetime.now(timezone.utc).isoformat(),
        message="WhatsApp bulk send completed.",
    )


def _update_group_email_job(job_id, **updates):
    with group_email_job_lock:
        job = group_email_jobs.get(job_id)
        if job is not None:
            job.update(updates)


def _run_group_email_send(job_id, drafts):
    for index, draft in enumerate(drafts):
        try:
            result = agent_workflows.build_send_graph(email_agent).invoke(
                {
                    "drafts": [draft],
                    "api_key": os.getenv("BREVO_API_KEY", ""),
                    "sender_email": os.getenv("BREVO_SENDER_EMAIL", ""),
                    "sender_name": os.getenv("BREVO_SENDER_NAME", ""),
                    "send_log_path": SEND_LOG_PATH,
                    "limit": 1,
                    "outreach_mode": "opted_in",
                }
            )
        except email_agent.EmailAgentError as error:
            _update_group_email_job(
                job_id,
                status="failed",
                error=str(error),
                completed_at=datetime.now(timezone.utc).isoformat(),
                message="Group email sending stopped after a provider or validation error.",
            )
            return
        except Exception as error:
            logger.exception("Group email sending failed unexpectedly.")
            _update_group_email_job(
                job_id,
                status="failed",
                error=str(error),
                completed_at=datetime.now(timezone.utc).isoformat(),
                message="Group email sending stopped due to a backend error.",
            )
            return

        sent = result["sent"]
        with group_email_job_lock:
            job = group_email_jobs.get(job_id)
            if job is not None:
                job["processed"] += 1
                job["sent"] += sent
                if sent == 0:
                    job["skipped"].append(
                        {
                            "company": draft.get("company_name") or "Unknown company",
                            "reason": (
                                "The recipient became ineligible or this group email "
                                "was already attempted."
                            ),
                        }
                    )

        if index + 1 < len(drafts):
            time.sleep(email_agent.SEND_INTERVAL_SECONDS)

    with group_email_job_lock:
        job = group_email_jobs.get(job_id)
        if job is not None:
            job.update(
                {
                    "status": "completed",
                    "completed_at": datetime.now(timezone.utc).isoformat(),
                    "message": (
                        f"Group email completed: {job['sent']} sent, "
                        f"{len(job['skipped'])} skipped."
                    ),
                }
            )


def _contact_key(value):
    return (value or "").strip().lower()


def _lead_id(email, fallback_identity=""):
    email_key = _contact_key(email)
    if email_key:
        identity = email_key
    else:
        identity = f"lead:{fallback_identity}"
    return sha256(identity.encode("utf-8")).hexdigest()[:20]


def _lead_row_id(row):
    map_identity = row.get("map_place_id") or row.get("map_cid")
    if map_identity:
        return _lead_id("", f"place:{map_identity}")
    fallback_identity = (
        row.get("candidate_id")
        or row.get("domain")
        or "|".join(
            (
                str(row.get("company_name") or ""),
                str(row.get("physical_address") or ""),
                str(row.get("public_phones") or ""),
            )
        )
    )
    return _lead_id(row.get("primary_email"), fallback_identity)


def _lead_group_lead_ids(group):
    return json.loads(group.get("lead_ids") or "[]")


def _to_frontend_lead_group(group):
    return {
        "id": group["group_id"],
        "name": group["name"],
        "leadIds": _lead_group_lead_ids(group),
    }


def _to_frontend_lead(
    row, draft=None, send_state=None, whatsapp_draft=None, whatsapp_send_state=None
):
    score = row.get("lead_score") or row.get("score") or 0
    try:
        score = max(0, min(100, int(float(score))))
    except (ValueError, TypeError):
        score = 0

    try:
        email_agent.validate_contact(row)
        consent_verified = True
    except email_agent.EmailAgentError:
        consent_verified = False
    try:
        whatsapp_agent.validate_recipient(row)
        whatsapp_consent_verified = True
    except whatsapp_agent.WhatsAppAgentError:
        whatsapp_consent_verified = False
    email_status = "Not generated"
    if send_state == "sent":
        email_status = "Sent"
    elif send_state == "failed":
        email_status = "Send failed"
    elif send_state == "unsubscribed":
        email_status = "Unsubscribed"
    elif send_state == "stop_followups":
        email_status = "Not interested"
    elif send_state == "hard_bounce":
        email_status = "Bounced"
    elif send_state == "spam":
        email_status = "Suppressed"
    elif draft:
        email_status = (
            "Approved"
            if (draft.get("approved_to_send") or "").lower() == "true"
            else "Draft generated"
        )
    elif send_state == "attempted":
        email_status = "Send attempted"

    company = (row.get("company_name") or "").strip() or "Unknown company"
    website = (row.get("website") or "").strip()
    email = (row.get("primary_email") or "").strip()
    return {
        "id": _lead_row_id(row),
        "company": company,
        "contact": (row.get("contact_name") or "").strip() or "Not provided",
        "role": (row.get("contact_role") or "").strip() or "Not provided",
        "email": email,
        "phone": (row.get("public_phones") or "").strip(),
        "phoneUpdated": (
            str(row.get("phone_updated") or "").strip().casefold() == "true"
        ),
        "phoneCallFeedback": (
            row.get("phone_call_feedback") or ""
        ).strip(),
        "searchKeyword": (row.get("search_keyword") or "").strip(),
        "whatsappPhone": (row.get("whatsapp_phone") or "").strip(),
        "whatsappConsent": (
            "Opt-in recorded"
            if whatsapp_consent_verified
            else "WhatsApp opt-in not verified"
        ),
        "whatsappConsentEvidence": (
            row.get("whatsapp_consent_evidence") or ""
        ).strip(),
        "whatsappEligible": whatsapp_consent_verified,
        "whatsappStatus": whatsapp_send_state or "Not sent",
        "whatsappDraft": (
            {
                "draftId": whatsapp_draft.get("draft_id", ""),
                "templateName": whatsapp_draft.get("template_name", ""),
                "templateLanguage": whatsapp_draft.get("template_language", ""),
                "body": whatsapp_draft.get("message_preview", ""),
            }
            if whatsapp_draft
            else None
        ),
        "website": website,
        "websiteStatus": (row.get("website_status") or "").strip(),
        "companyNameSourceUrl": (
            row.get("company_name_source_url") or ""
        ).strip(),
        "emailSourceDetails": (row.get("email_source_details") or "").strip(),
        "phoneSourceDetails": (row.get("phone_source_details") or "").strip(),
        "physicalAddress": (row.get("physical_address") or "").strip(),
        "mapSourceUrl": (row.get("map_source_url") or "").strip(),
        "leadSource": (row.get("lead_source") or "").strip(),
        "discoverySources": (row.get("discovery_sources") or "").strip(),
        "sourceUrls": (row.get("source_urls") or "").strip(),
        "mapCategory": (row.get("map_category") or "").strip(),
        "mapRating": (row.get("map_rating") or "").strip(),
        "mapReviewCount": (row.get("map_review_count") or "").strip(),
        "industry": (row.get("industry") or row.get("business_type") or "").strip()
        or "Not provided",
        "location": (row.get("location") or "").strip() or "Not provided",
        "score": score,
        "qualification": (
            "Qualified" if score >= QUALIFIED_LEAD_SCORE else "Needs review"
        ),
        "emailStatus": email_status,
        "source": (
            row.get("lead_source")
            or row.get("source")
            or row.get("search_queries")
            or ""
        ).strip()
        or "Lead file",
        "consent": "Opt-in recorded" if consent_verified else "Consent not verified",
        "consentEvidence": (row.get("consent_evidence") or "").strip(),
        "companyDescription": (row.get("google_description") or "").strip(),
        "summary": (row.get("reason") or "").strip(),
        "opportunities": [
            item.strip()
            for item in (row.get("potential_use_case") or "").split(";")
            if item.strip()
        ],
        "evidence": (row.get("evidence") or "").strip(),
        "draft": (
            {
                "draftId": draft.get("draft_id", ""),
                "subject": draft.get("subject", ""),
                "body": draft.get("text_content", ""),
                "outreachType": draft.get("outreach_type", "opted_in"),
            }
            if draft
            else None
        ),
    }


def _get_leads():
    leads = _read_rows(LEADS_PATH)
    drafts = _read_rows(DRAFTS_PATH)
    send_rows = _read_rows(SEND_LOG_PATH)
    whatsapp_drafts = _read_rows(WHATSAPP_DRAFTS_PATH)
    whatsapp_send_rows = _read_rows(WHATSAPP_SEND_LOG_PATH)
    draft_by_email = {}
    for draft in drafts:
        draft_by_email[_contact_key(draft.get("primary_email"))] = draft

    latest_send = {}
    for entry in send_rows:
        email = _contact_key(entry.get("email"))
        if email:
            latest_send[email] = entry.get("status", "")
    whatsapp_draft_by_email = {
        _contact_key(draft.get("primary_email")): draft
        for draft in whatsapp_drafts
    }
    latest_whatsapp_send = {}
    for entry in whatsapp_send_rows:
        email = _contact_key(entry.get("primary_email"))
        if email:
            latest_whatsapp_send[email] = entry.get("status", "")

    result = []
    for lead in leads:
        email_key = _contact_key(lead.get("primary_email"))
        result.append(
            _to_frontend_lead(
                lead,
                draft_by_email.get(email_key),
                latest_send.get(email_key),
                whatsapp_draft_by_email.get(email_key),
                latest_whatsapp_send.get(email_key),
            )
        )
    return result


def _normalize_header(value):
    return "_".join(str(value).strip().lower().replace("-", " ").split())


def _normalize_import_row(row, filename):
    aliases = {
        "company": "company_name",
        "business": "company_name",
        "business_name": "company_name",
        "email": "primary_email",
        "email_address": "primary_email",
        "contact_email": "primary_email",
        "name": "contact_name",
        "contact": "contact_name",
        "contact_person": "contact_name",
        "full_name": "contact_name",
        "title": "contact_role",
        "role": "contact_role",
        "phone": "public_phones",
        "phone_no": "public_phones",
        "phone_number": "public_phones",
        "phone_numbers": "public_phones",
        "contact_phone": "public_phones",
        "contact_number": "public_phones",
        "telephone": "public_phones",
        "telephone_number": "public_phones",
        "mobile": "public_phones",
        "mobile_no": "public_phones",
        "mobile_number": "public_phones",
        "mobile_phone": "public_phones",
        "phone_mobile": "public_phones",
        "cell": "public_phones",
        "cell_phone": "public_phones",
        "whatsapp": "whatsapp_phone",
        "whatsapp_number": "whatsapp_phone",
        "whatsapp_phone_number": "whatsapp_phone",
        "score": "lead_score",
        "consent": "contact_consent",
        "opt_out": "unsubscribed",
    }
    normalized = {}
    for key, value in row.items():
        if key is None:
            continue
        column = _normalize_header(key)
        column = aliases.get(column, column)
        if column in LEAD_FIELDS:
            value = str(value or "").strip()
            if column == "public_phones" and normalized.get(column) and value:
                existing_numbers = normalized[column].split(", ")
                if value not in existing_numbers:
                    normalized[column] = f"{normalized[column]}, {value}"
            else:
                normalized[column] = value

    normalized["primary_email"] = email_agent.validate_email(
        normalized.get("primary_email", "")
    )
    if not normalized.get("company_name"):
        raise ValueError("company_name is required for every imported row.")
    normalized.setdefault("unsubscribed", "false")
    normalized.setdefault("do_not_contact", "false")
    normalized["source"] = normalized.get("source") or filename
    return {field: normalized.get(field, "") for field in LEAD_FIELDS}


def _parse_import_file(filename, content):
    suffix = Path(filename).suffix.lower()
    if suffix not in {".csv", ".xlsx"}:
        raise HTTPException(
            status_code=415, detail="Only CSV and XLSX lead files are supported."
        )
    try:
        import pandas as pd

        source = io.BytesIO(content)
        frame = (
            pd.read_csv(source, dtype=str, keep_default_na=False)
            if suffix == ".csv"
            else pd.read_excel(source, dtype=str, keep_default_na=False)
        )
    except Exception as error:
        raise HTTPException(
            status_code=422, detail=f"Could not read the uploaded file: {error}"
        ) from error
    if len(frame.index) > MAX_IMPORT_ROWS:
        raise HTTPException(
            status_code=413,
            detail=f"Import is limited to {MAX_IMPORT_ROWS} rows per file.",
        )
    imported = []
    skipped = []
    for index, raw in enumerate(frame.to_dict(orient="records"), start=2):
        try:
            imported.append(_normalize_import_row(raw, Path(filename).name))
        except (ValueError, email_agent.EmailAgentError) as error:
            skipped.append({"row": index, "reason": str(error)})
    if not imported:
        raise HTTPException(
            status_code=422,
            detail={
                "message": "No valid lead rows were found.",
                "skipped": skipped[:25],
            },
        )
    return imported, skipped


def _merge_leads(imported):
    with state_lock:
        existing = _read_rows(LEADS_PATH)
        by_email = {
            _contact_key(row.get("primary_email")): {
                **{field: "" for field in LEAD_FIELDS},
                **row,
            }
            for row in existing
            if _contact_key(row.get("primary_email"))
        }
        added = 0
        for row in imported:
            key = _contact_key(row.get("primary_email"))
            if key not in by_email:
                added += 1
            previous = by_email.get(key, {})
            by_email[key] = {
                **previous,
                **{field: value for field, value in row.items() if value != ""},
                "primary_email": row["primary_email"],
            }
        merged = list(by_email.values())
        _write_rows(LEADS_PATH, merged, LEAD_FIELDS)
    return added, len(imported) - added, len(merged)


def _extract_discovery_reference(filename, content):
    try:
        return extract_campaign_brief(
            filename,
            content,
            os.getenv("OPENAI_API_KEY", ""),
            os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
        )
    except CampaignBriefError as error:
        raise HTTPException(status_code=error.status_code, detail=str(error)) from error


def _run_discovery(
    job_id,
    lead_count,
    targeting_prompt,
    reference_filename,
    reference_content,
    search_keyword="",
):
    try:
        from backend import leadscode

        def report_progress(message):
            with job_lock:
                if job_id in jobs and jobs[job_id]["status"] == "running":
                    jobs[job_id]["message"] = message

        with job_lock:
            jobs[job_id]["message"] = "Running the LangGraph lead discovery workflow."
        reference_text = ""
        generated_leads = []
        if reference_filename:
            report_progress(f"Reading reference file: {reference_filename}.")
            reference_text = _extract_discovery_reference(
                reference_filename, reference_content
            )
        graph = agent_workflows.build_lead_discovery_graph(leadscode)
        for update in graph.stream(
            {
                "output_dir": str(OUTPUT),
                "target_leads": lead_count,
                "targeting_prompt": targeting_prompt,
                "search_keyword": search_keyword,
                "reference_text": reference_text,
                "progress_callback": report_progress,
            },
            stream_mode="updates",
        ):
            node_result = next(iter(update.values()))
            if "final_leads" in node_result:
                generated_leads = node_result["final_leads"]
            with job_lock:
                jobs[job_id]["message"] = node_result["status"]
        search_keyword = search_keyword.strip()
        if search_keyword and generated_leads:
            generated_ids = {_lead_row_id(lead) for lead in generated_leads}
            for lead in generated_leads:
                lead["search_keyword"] = search_keyword

            with state_lock:
                saved_rows = _read_rows(LEADS_PATH)
                matched_ids = set()
                for row in saved_rows:
                    row_id = _lead_row_id(row)
                    if row_id in generated_ids:
                        row["search_keyword"] = search_keyword
                        matched_ids.add(row_id)
                if matched_ids:
                    fields = tuple(
                        dict.fromkeys(
                            (
                                *LEAD_FIELDS,
                                *(key for row in saved_rows for key in row),
                            )
                        )
                    )
                    _write_rows(LEADS_PATH, saved_rows, fields)
                if matched_ids != generated_ids:
                    logger.warning(
                        "Could not persist search keyword for %s generated lead(s).",
                        len(generated_ids - matched_ids),
                    )
        saved_leads = _get_leads()
        new_lead_count = len(generated_leads)
        if not new_lead_count:
            result_message = "Discovery completed; no new qualified leads were found."
        elif new_lead_count < lead_count:
            result_message = (
                f"Found {new_lead_count} of {lead_count} requested qualified leads."
            )
        else:
            result_message = (
                f"Found and saved {new_lead_count} new lead"
                f"{'' if new_lead_count == 1 else 's'}."
            )
        with job_lock:
            jobs[job_id].update(
                {
                    "status": "completed",
                    "message": result_message,
                    "lead_count": new_lead_count,
                    "total_lead_count": len(saved_leads),
                    "new_leads": generated_leads,
                    "requested_lead_count": lead_count,
                    "skipped_rows": 0,
                    "completed_at": datetime.now(timezone.utc).isoformat(),
                }
            )
    except Exception as error:
        logger.exception("Lead discovery failed.")
        with job_lock:
            jobs[job_id].update(
                {
                    "status": "failed",
                    "message": "Lead discovery failed.",
                    "error": str(error),
                    "completed_at": datetime.now(timezone.utc).isoformat(),
                }
            )


def _webhook_configuration():
    public_url = os.getenv("BREVO_WEBHOOK_PUBLIC_URL", "").strip()
    public_https_url = email_agent.is_https_url(public_url)
    event_ready = public_https_url and len(
        os.getenv("BREVO_EVENT_WEBHOOK_TOKEN", "")
    ) >= 32
    inbound_ready = (
        public_https_url
        and bool(os.getenv("OPENAI_API_KEY"))
        and len(os.getenv("BREVO_INBOUND_WEBHOOK_TOKEN", "")) >= 32
    )
    enabled = (
        os.getenv("BREVO_AUTOMATIC_FOLLOWUPS", "").strip().lower()
        in email_agent.TRUE_VALUES
    )
    missing = []
    if not public_https_url:
        missing.append("a publicly reachable HTTPS backend URL")
    if not event_ready:
        missing.append("BREVO_EVENT_WEBHOOK_TOKEN (at least 32 characters)")
    if not inbound_ready:
        missing.append("BREVO_INBOUND_WEBHOOK_TOKEN and OPENAI_API_KEY")
    if not os.getenv("BREVO_API_KEY") or not os.getenv("BREVO_SENDER_EMAIL"):
        missing.append("Brevo API and sender credentials")
    if not enabled:
        missing.append("BREVO_AUTOMATIC_FOLLOWUPS=true")
    return {
        "enabled": enabled,
        "ready": bool(
            enabled
            and event_ready
            and inbound_ready
            and os.getenv("BREVO_API_KEY")
            and os.getenv("BREVO_SENDER_EMAIL")
        ),
        "event_webhook_ready": bool(event_ready),
        "inbound_webhook_ready": bool(inbound_ready),
        "missing": missing,
        "public_url": public_url if public_https_url else "",
    }


def _parse_utc_datetime(value):
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(timezone.utc)


def _followup_candidates(
    send_rows, reply_rows, inbound_receipts, provider_events, lead_rows, now
):
    now_utc = now.astimezone(timezone.utc)
    replies = {
        _contact_key(row.get("email"))
        for row in [*reply_rows, *inbound_receipts]
    }
    suppressed = {
        _contact_key(row.get("email"))
        for row in send_rows
        if row.get("status") in email_agent.SUPPRESSION_STATUSES
    }
    suppressed.update(
        _contact_key(row.get("email"))
        for row in provider_events
        if row.get("event") in {"hard_bounce", "spam", "unsubscribed", "invalid"}
    )
    attempted_followups = {
        row.get("followup_of")
        for row in send_rows
        if row.get("followup_of")
    }
    already_sent = {
        row.get("followup_of"): row
        for row in send_rows
        if row.get("followup_of")
    }
    leads_by_email = {
        _contact_key(row.get("primary_email")): row
        for row in lead_rows
        if row.get("primary_email")
    }
    candidates = []
    seen_originals = set()
    for row in send_rows:
        original_id = (row.get("draft_id") or "").strip()
        email = _contact_key(row.get("email"))
        if (
            row.get("status") != "sent"
            or row.get("outreach_type") != "opted_in"
            or row.get("followup_of")
            or not original_id
            or original_id in seen_originals
        ):
            continue
        seen_originals.add(original_id)
        contact = {**row, **leads_by_email.get(email, {})}
        contact["primary_email"] = email
        try:
            email_agent.validate_contact(contact, outreach_mode="opted_in")
        except email_agent.EmailAgentError:
            continue
        if email in replies or email in suppressed:
            continue
        sent_at = _parse_utc_datetime(
            row.get("sent_at") or row.get("attempted_at")
        )
        if sent_at is None:
            continue
        due_at = email_agent.add_business_days(sent_at, days=2)
        candidates.append(
            {
                "original": row,
                "contact": contact,
                "original_id": original_id,
                "email": email,
                "due_at": due_at,
                "due": due_at <= now_utc.astimezone(due_at.tzinfo),
                "attempted": original_id in attempted_followups,
                "followup": already_sent.get(original_id),
            }
        )
    return candidates


def run_due_followups(now=None):
    configuration = _webhook_configuration()
    if not configuration["ready"]:
        raise email_agent.EmailAgentError(
            "Automatic follow-ups are not ready: "
            + ", ".join(configuration["missing"])
        )
    now = now or datetime.now(timezone.utc)
    with state_lock:
        send_rows = _read_rows(SEND_LOG_PATH)
        reply_rows = _read_rows(REPLY_EVENTS_PATH)
        inbound_receipts = _read_rows(INBOUND_RECEIPTS_PATH)
        provider_events = _read_rows(PROVIDER_EVENTS_PATH)
        lead_rows = _read_rows(LEADS_PATH)
        due = [
            item
            for item in _followup_candidates(
                send_rows,
                reply_rows,
                inbound_receipts,
                provider_events,
                lead_rows,
                now,
            )
            if item["due"] and not item["attempted"]
        ]
        drafts = []
        for item in due[: email_agent.MAX_EMAILS_PER_RUN]:
            followup_id = sha256(
                item["original_id"].encode("utf-8")
            ).hexdigest()[:32]
            draft = dict(item["original"])
            draft.update(
                {
                    field: item["contact"].get(field, "")
                    for field in (
                        "contact_consent",
                        "consent_evidence",
                        "consent_timestamp",
                        "unsubscribe_url",
                        "unsubscribed",
                        "do_not_contact",
                    )
                }
            )
            draft.update(
                {
                    "primary_email": item["email"],
                    "draft_id": f"followup-{followup_id}",
                    "approved_to_send": "true",
                    "followup_of": item["original_id"],
                    "outreach_type": "opted_in",
                }
            )
            drafts.append(draft)
        if not drafts:
            return 0
        sent = email_agent.send_approved_drafts(
            drafts,
            os.getenv("BREVO_API_KEY", ""),
            os.getenv("BREVO_SENDER_EMAIL", ""),
            os.getenv("BREVO_SENDER_NAME", ""),
            SEND_LOG_PATH,
            limit=len(drafts),
            outreach_mode="opted_in",
        )
    return sent


def _followup_worker():
    while not followup_stop_event.is_set():
        try:
            run_due_followups()
        except email_agent.EmailAgentError as error:
            logger.warning("Automatic follow-ups are not ready: %s", error)
        except Exception:
            logger.exception("Automatic follow-up processing failed.")
        if followup_stop_event.wait(300):
            return


@app.on_event("startup")
def startup_mongodb():
    """Initialize MongoDB when FastAPI starts."""
    try:
        app.state.mongodb = connect_to_mongodb()
    except ServerSelectionTimeoutError as error:
        app.state.mongodb = None
        logger.warning(
            "MongoDB is unavailable; continuing with CSV-backed workflows: %s",
            error,
        )


@app.on_event("startup")
def start_followup_worker():
    global followup_thread
    configuration = _webhook_configuration()
    if not configuration["ready"]:
        return
    followup_stop_event.clear()
    if followup_thread and followup_thread.is_alive():
        return
    followup_thread = threading.Thread(
        target=_followup_worker,
        name="brevo-followups",
        daemon=True,
    )
    followup_thread.start()


@app.get("/api/health")
def health():
    configuration = _webhook_configuration()
    return {
        "status": "ok",
        "providers": {
            "lead_discovery": bool(
                os.getenv("SERPER_API_KEY") and os.getenv("OPENAI_API_KEY")
            ),
            "draft_generation": bool(os.getenv("OPENAI_API_KEY")),
            "email_sending": bool(
                os.getenv("BREVO_API_KEY") and os.getenv("BREVO_SENDER_EMAIL")
            ),
            "whatsapp_sending": whatsapp_agent.configuration_ready(),
            "permission_request": bool(
                os.getenv("BREVO_API_KEY")
                and os.getenv("BREVO_SENDER_EMAIL")
                and os.getenv("BREVO_REPLY_TO_EMAIL")
            ),
            "inbound_webhook": bool(
                configuration["inbound_webhook_ready"]
            ),
            "brevo_event_webhook": configuration["event_webhook_ready"],
            "followup_automation": configuration["ready"],
        },
    }


@app.get("/api/openai-usage")
def openai_usage():
    return get_usage()


@app.get("/api/leads")
def list_leads():
    with state_lock:
        leads = _get_leads()
    return {"leads": leads, "total": len(leads)}


@app.get("/api/lead-groups")
def list_lead_groups():
    with state_lock:
        groups = _read_rows(LEAD_GROUPS_PATH)
    return {"groups": [_to_frontend_lead_group(group) for group in groups]}


@app.get("/api/lead-groups/{group_id}")
def get_lead_group(group_id: str):
    with state_lock:
        group = next(
            (
                item
                for item in _read_rows(LEAD_GROUPS_PATH)
                if item["group_id"] == group_id
            ),
            None,
        )
        if group is None:
            raise HTTPException(status_code=404, detail="Group not found.")
        member_ids = set(_lead_group_lead_ids(group))
        leads = [
            lead for lead in _get_leads() if lead["id"] in member_ids
        ]
    return {"group": _to_frontend_lead_group(group), "leads": leads}


@app.post("/api/lead-groups", status_code=201)
def create_lead_group(payload: LeadGroupCreate):
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=422, detail="Group name is required.")

    with state_lock:
        groups = _read_rows(LEAD_GROUPS_PATH)
        if any(group["name"].casefold() == name.casefold() for group in groups):
            raise HTTPException(
                status_code=409,
                detail="A group with this name already exists.",
            )
        group = {
            "group_id": uuid.uuid4().hex,
            "name": name,
            "lead_ids": "[]",
        }
        groups.append(group)
        _write_rows(LEAD_GROUPS_PATH, groups, LEAD_GROUP_FIELDS)
    return _to_frontend_lead_group(group)


@app.post("/api/lead-groups/{group_id}/leads/{lead_id}")
def add_lead_to_group(group_id: str, lead_id: str):
    with state_lock:
        groups = _read_rows(LEAD_GROUPS_PATH)
        group = next(
            (item for item in groups if item["group_id"] == group_id),
            None,
        )
        if group is None:
            raise HTTPException(status_code=404, detail="Group not found.")

        leads = _read_rows(LEADS_PATH)
        lead = next(
            (item for item in leads if _lead_row_id(item) == lead_id),
            None,
        )
        if lead is None:
            raise HTTPException(status_code=404, detail="Lead not found.")
        if not _contact_key(lead.get("primary_email")):
            raise HTTPException(
                status_code=422,
                detail="This lead has no email address and cannot be added to a group.",
            )

        lead_ids = _lead_group_lead_ids(group)
        if lead_id not in lead_ids:
            lead_ids.append(lead_id)
            group["lead_ids"] = json.dumps(lead_ids)
            _write_rows(LEAD_GROUPS_PATH, groups, LEAD_GROUP_FIELDS)
    return _to_frontend_lead_group(group)


@app.delete("/api/lead-groups/{group_id}/leads/{lead_id}")
def remove_lead_from_group(group_id: str, lead_id: str):
    with state_lock:
        groups = _read_rows(LEAD_GROUPS_PATH)
        group = next(
            (item for item in groups if item["group_id"] == group_id),
            None,
        )
        if group is None:
            raise HTTPException(status_code=404, detail="Group not found.")

        lead_ids = _lead_group_lead_ids(group)
        remaining_lead_ids = [
            member_id for member_id in lead_ids if member_id != lead_id
        ]
        if remaining_lead_ids != lead_ids:
            group["lead_ids"] = json.dumps(remaining_lead_ids)
            _write_rows(LEAD_GROUPS_PATH, groups, LEAD_GROUP_FIELDS)
    return _to_frontend_lead_group(group)


@app.post("/api/lead-groups/{group_id}/members")
def add_leads_to_group(group_id: str, payload: LeadGroupMembersAdd):
    with state_lock:
        groups = _read_rows(LEAD_GROUPS_PATH)
        group = next(
            (item for item in groups if item["group_id"] == group_id),
            None,
        )
        if group is None:
            raise HTTPException(status_code=404, detail="Group not found.")

        leads_by_id = {
            _lead_row_id(lead): lead for lead in _read_rows(LEADS_PATH)
        }
        requested_ids = list(dict.fromkeys(payload.lead_ids))
        if any(lead_id not in leads_by_id for lead_id in requested_ids):
            raise HTTPException(
                status_code=404,
                detail="One or more selected leads no longer exist.",
            )
        if any(
            not _contact_key(leads_by_id[lead_id].get("primary_email"))
            for lead_id in requested_ids
        ):
            raise HTTPException(
                status_code=422,
                detail=(
                    "One or more selected leads have no email address and "
                    "cannot be added to a group."
                ),
            )

        lead_ids = _lead_group_lead_ids(group)
        updated_lead_ids = list(dict.fromkeys([*lead_ids, *requested_ids]))
        if updated_lead_ids != lead_ids:
            group["lead_ids"] = json.dumps(updated_lead_ids)
            _write_rows(LEAD_GROUPS_PATH, groups, LEAD_GROUP_FIELDS)
    return _to_frontend_lead_group(group)


@app.post("/api/lead-groups/{group_id}/send-email", status_code=202)
def send_lead_group_email(group_id: str, payload: LeadGroupEmailSend):
    if not payload.confirm:
        raise HTTPException(
            status_code=400,
            detail="Explicit confirmation is required to send group email.",
        )
    subject_template = payload.subject.strip()
    body_template = payload.body.strip()
    if not subject_template or not body_template:
        raise HTTPException(
            status_code=422,
            detail="A non-empty email subject and body are required.",
        )
    if not os.getenv("BREVO_API_KEY") or not os.getenv("BREVO_SENDER_EMAIL"):
        raise HTTPException(
            status_code=503,
            detail="Set BREVO_API_KEY and BREVO_SENDER_EMAIL in the backend .env before sending.",
        )

    with group_email_job_lock:
        if any(
            job.get("group_id") == group_id and job.get("status") == "running"
            for job in group_email_jobs.values()
        ):
            raise HTTPException(
                status_code=409,
                detail="A group email send is already running for this group.",
            )

        with state_lock:
            groups = _read_rows(LEAD_GROUPS_PATH)
            group = next(
                (item for item in groups if item["group_id"] == group_id),
                None,
            )
            if group is None:
                raise HTTPException(status_code=404, detail="Group not found.")

            leads_by_id = {
                _lead_row_id(lead): lead for lead in _read_rows(LEADS_PATH)
            }
            send_log = _read_rows(SEND_LOG_PATH)
            suppressed_emails = {
                _contact_key(row.get("email"))
                for row in send_log
                if row.get("status") in email_agent.SUPPRESSION_STATUSES
            }
            skipped = []
            eligible_drafts = []
            seen_emails = set()
            seen_unsubscribe_urls = set()

            for lead_id in _lead_group_lead_ids(group):
                lead = leads_by_id.get(lead_id)
                if lead is None:
                    skipped.append(
                        {
                            "company": "Unknown company",
                            "reason": "The lead is no longer available.",
                        }
                    )
                    continue
                company = (
                    (lead.get("company_name") or "").strip() or "Unknown company"
                )
                email = (lead.get("primary_email") or "").strip()
                if not email:
                    skipped.append(
                        {"company": company, "reason": "No email address is available."}
                    )
                    continue

                try:
                    email = email_agent.validate_email(email)
                except email_agent.EmailAgentError as error:
                    skipped.append({"company": company, "reason": str(error)})
                    continue

                normalized_email = _contact_key(email)
                if normalized_email in suppressed_emails:
                    skipped.append(
                        {"company": company, "reason": "Recipient is suppressed."}
                    )
                    continue

                draft = {
                    **lead,
                    "primary_email": email,
                    "draft_id": sha256(
                        (
                            f"{group_id}\n{lead_id}\n"
                            f"{subject_template}\n{body_template}"
                        ).encode("utf-8")
                    ).hexdigest()[:32],
                    "subject": subject_template,
                    "text_content": body_template,
                    "approved_to_send": "true",
                    "outreach_type": "opted_in",
                }
                try:
                    email_agent.validate_contact(
                        draft,
                        require_approval=True,
                        outreach_mode="opted_in",
                    )
                except email_agent.EmailAgentError as error:
                    skipped.append({"company": company, "reason": str(error)})
                    continue
                if normalized_email in seen_emails:
                    skipped.append(
                        {
                            "company": company,
                            "reason": "This email address is duplicated in the group.",
                        }
                    )
                    continue
                unsubscribe_url = (draft.get("unsubscribe_url") or "").strip()
                if unsubscribe_url in seen_unsubscribe_urls:
                    skipped.append(
                        {
                            "company": company,
                            "reason": "The unsubscribe link must be unique per recipient.",
                        }
                    )
                    continue
                seen_emails.add(normalized_email)
                seen_unsubscribe_urls.add(unsubscribe_url)
                eligible_drafts.append(draft)

            if eligible_drafts:
                existing_drafts = _read_rows(DRAFTS_PATH)
                new_by_id = {
                    draft["draft_id"]: draft for draft in eligible_drafts
                }
                retained_drafts = [
                    draft
                    for draft in existing_drafts
                    if draft.get("draft_id") not in new_by_id
                ]
                _write_rows(
                    DRAFTS_PATH,
                    [*retained_drafts, *eligible_drafts],
                    DRAFT_FIELDS,
                )

        job_id = str(uuid.uuid4())
        created_at = datetime.now(timezone.utc).isoformat()
        job = {
            "job_id": job_id,
            "group_id": group_id,
            "group_name": group["name"],
            "status": "running" if eligible_drafts else "completed",
            "message": (
                "Group email send started."
                if eligible_drafts
                else "No eligible recipients were found; no emails were sent."
            ),
            "total": len(eligible_drafts),
            "processed": 0,
            "sent": 0,
            "skipped": skipped,
            "error": "",
            "created_at": created_at,
        }
        if not eligible_drafts:
            job["completed_at"] = created_at
        group_email_jobs[job_id] = job
        if eligible_drafts:
            group_email_executor.submit(
                _run_group_email_send,
                job_id,
                eligible_drafts,
            )
    return dict(job)


@app.get("/api/lead-group-email-jobs/{job_id}")
def get_lead_group_email_job(job_id: str):
    with group_email_job_lock:
        job = group_email_jobs.get(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="Group email job not found.")
        return dict(job)


@app.patch("/api/leads/{lead_id}/contact-details")
def update_lead_contact_details(lead_id: str, payload: LeadContactUpdate):
    with state_lock:
        leads = _read_rows(LEADS_PATH)
        for lead in leads:
            if _lead_row_id(lead) != lead_id:
                continue

            phone = payload.phone.strip()
            current_phone = (lead.get("public_phones") or "").strip()
            if phone != current_phone:
                lead["public_phones"] = phone
                lead["phone_updated"] = "true"
            lead["phone_call_feedback"] = payload.phone_call_feedback.strip()

            fieldnames = tuple(dict.fromkeys((*lead.keys(), *LEAD_FIELDS)))
            _write_rows(LEADS_PATH, leads, fieldnames)
            return _to_frontend_lead(lead)

    raise HTTPException(status_code=404, detail="Lead not found.")


@app.get("/api/leads/export")
def download_leads_excel():
    if not LEADS_EXCEL_PATH.is_file():
        raise HTTPException(
            status_code=404,
            detail="No generated leads spreadsheet is available.",
        )
    return FileResponse(
        LEADS_EXCEL_PATH,
        media_type=(
            "application/vnd.openxmlformats-officedocument."
            "spreadsheetml.sheet"
        ),
        filename="leads.xlsx",
    )


@app.post("/api/leads/import")
async def import_leads(
    request: Request,
    filename: str = Query(min_length=1, max_length=255),
):
    content = await request.body()
    if not content:
        raise HTTPException(status_code=400, detail="The uploaded file is empty.")
    if len(content) > MAX_IMPORT_BYTES:
        raise HTTPException(
            status_code=413, detail="The maximum upload size is 10 MB."
        )
    rows, skipped = _parse_import_file(filename, content)
    added, updated, total = _merge_leads(rows)
    return {
        "added": added,
        "updated": updated,
        "skipped": skipped[:25],
        "total": total,
        "leads": _get_leads(),
    }


@app.post("/api/leads/discover", status_code=202)
async def start_lead_discovery(
    lead_count: int = Form(default=20, ge=1, le=MAX_DISCOVERY_COUNT),
    targeting_prompt: str = Form(default="", max_length=MAX_TARGETING_PROMPT_CHARS),
    search_keyword: str = Form(default="", max_length=80),
    reference_file: UploadFile | None = File(default=None),
):
    if not os.getenv("SERPER_API_KEY") or not os.getenv("OPENAI_API_KEY"):
        raise HTTPException(
            status_code=503,
            detail="Lead discovery requires SERPER_API_KEY and OPENAI_API_KEY in the backend .env.",
        )
    reference_filename = ""
    reference_content = b""
    if reference_file is None:
        raise HTTPException(
            status_code=422,
            detail=(
                "Upload a DOCX, PDF, or JPEG campaign brief describing your offering "
                "and ideal customers before generating leads."
            ),
        )
    reference_filename = Path(reference_file.filename or "").name
    reference_content = await reference_file.read(MAX_IMPORT_BYTES + 1)
    if len(reference_content) > MAX_IMPORT_BYTES:
        raise HTTPException(status_code=413, detail="Campaign briefs are limited to 10 MB.")
    if not reference_content:
        raise HTTPException(status_code=400, detail="The campaign brief is empty.")
    if Path(reference_filename).suffix.lower() not in {
        ".docx",
        ".pdf",
        ".jpg",
        ".jpeg",
    }:
        raise HTTPException(
            status_code=415,
            detail="Campaign briefs must be DOCX, PDF, JPG, or JPEG.",
        )
    with job_lock:
        running = next(
            (
                job_id
                for job_id, job in jobs.items()
                if job["status"] == "running"
            ),
            None,
        )
        if running:
            raise HTTPException(
                status_code=409,
                detail="A lead discovery job is already running. Wait for it to finish before starting another.",
            )
        job_id = str(uuid.uuid4())
        jobs[job_id] = {
            "job_id": job_id,
            "status": "running",
            "message": f"Lead discovery started for up to {lead_count} leads.",
            "requested_lead_count": lead_count,
            "search_keyword": search_keyword.strip(),
            "started_at": datetime.now(timezone.utc).isoformat(),
        }
        targeting_prompt = targeting_prompt.strip()
        search_keyword = search_keyword.strip()
        if search_keyword:
            targeting_prompt = "\n".join(
                filter(
                    None,
                    (
                        targeting_prompt,
                        f"Search keyword: {search_keyword}",
                    ),
                )
            )
        job_executor.submit(
            _run_discovery,
            job_id,
            lead_count,
            targeting_prompt,
            reference_filename,
            reference_content,
            search_keyword,
        )
    return dict(jobs[job_id])


@app.get("/api/jobs/{job_id}")
def get_job(job_id: str):
    with job_lock:
        job = jobs.get(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Job not found.")
        return dict(job)


@app.post("/api/leads/{lead_id}/draft")
def create_draft(lead_id: str, payload: DraftRequest):
    with state_lock:
        lead = next(
            (
                row
                for row in _read_rows(LEADS_PATH)
                if _lead_row_id(row) == lead_id
            ),
            None,
        )
        if not lead:
            raise HTTPException(status_code=404, detail="Lead not found.")
        if not (lead.get("primary_email") or "").strip():
            raise HTTPException(
                status_code=422,
                detail="This lead has no email address available for drafting.",
            )
        if any(
            _contact_key(row.get("email")) == _contact_key(lead.get("primary_email"))
            and row.get("status") in email_agent.SUPPRESSION_STATUSES
            for row in _read_rows(SEND_LOG_PATH)
        ):
            raise HTTPException(
                status_code=409, detail="This address is on the suppression list."
            )

        mode = payload.outreach_type or (
            "opted_in"
            if (lead.get("contact_consent") or "").strip().lower() == "opted_in"
            else "permission_request"
        )
        if mode not in {"opted_in", "permission_request"}:
            raise HTTPException(status_code=422, detail="Unsupported outreach type.")
        if mode == "permission_request" and not os.getenv("BREVO_REPLY_TO_EMAIL"):
            raise HTTPException(
                status_code=503,
                detail="Set BREVO_REPLY_TO_EMAIL in the backend .env before drafting an initial permission request.",
            )
        if not os.getenv("OPENAI_API_KEY"):
            raise HTTPException(
                status_code=503,
                detail="Set OPENAI_API_KEY in the backend .env before generating drafts.",
            )
        if not (lead.get("campaign_brief") or "").strip():
            raise HTTPException(
                status_code=422,
                detail=(
                    "This lead has no campaign brief. Upload a brief and generate "
                    "or import the lead with it before creating an email draft."
                ),
            )
        try:
            result = agent_workflows.build_draft_graph(
                email_agent, DRAFTS_PATH, DRAFT_FIELDS
            ).invoke(
                {
                    "lead": lead,
                    "outreach_mode": mode,
                    "business_requirement": payload.business_requirement,
                    "api_key": os.getenv("OPENAI_API_KEY", ""),
                    "model": os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
                    "reply_to_email": os.getenv("BREVO_REPLY_TO_EMAIL", ""),
                    "send_log_path": SEND_LOG_PATH,
                }
            )
        except email_agent.EmailAgentError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        created = result["draft"]
    return {"lead": _to_frontend_lead(lead, created)}


@app.patch("/api/drafts/{draft_id}")
def update_draft(draft_id: str, payload: DraftUpdate):
    with state_lock:
        drafts = _read_rows(DRAFTS_PATH)
        draft = next((row for row in drafts if row.get("draft_id") == draft_id), None)
        if not draft:
            raise HTTPException(status_code=404, detail="Draft not found.")
        draft["subject"] = payload.subject.strip()
        draft["text_content"] = payload.body.strip()
        draft["approved_to_send"] = "false"
        _write_rows(DRAFTS_PATH, drafts, DRAFT_FIELDS)
    return {"saved": True}


@app.delete("/api/drafts/{draft_id}")
def reject_draft(draft_id: str):
    with state_lock:
        drafts = _read_rows(DRAFTS_PATH)
        retained = [row for row in drafts if row.get("draft_id") != draft_id]
        if len(retained) == len(drafts):
            raise HTTPException(status_code=404, detail="Draft not found.")
        _write_rows(DRAFTS_PATH, retained, DRAFT_FIELDS)
    return {"deleted": True}


@app.post("/api/leads/{lead_id}/whatsapp-draft")
def create_whatsapp_draft(lead_id: str):
    with state_lock:
        lead = next(
            (
                row
                for row in _read_rows(LEADS_PATH)
                if _lead_row_id(row) == lead_id
            ),
            None,
        )
        if not lead:
            raise HTTPException(status_code=404, detail="Lead not found.")
        try:
            whatsapp_agent.validate_recipient(lead)
            preview = whatsapp_agent.template_preview(
                os.getenv("WHATSAPP_TEMPLATE_BODY", ""),
                lead.get("contact_name", ""),
                lead.get("company_name", ""),
            )
        except whatsapp_agent.WhatsAppAgentError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        template_name = os.getenv("WHATSAPP_TEMPLATE_NAME", "").strip()
        template_language = os.getenv("WHATSAPP_TEMPLATE_LANGUAGE", "").strip()
        if not template_name or not template_language:
            raise HTTPException(
                status_code=503,
                detail="Configure the approved WhatsApp template name and language in the backend .env.",
            )

        drafts = _read_rows(WHATSAPP_DRAFTS_PATH)
        draft = next(
            (
                row
                for row in drafts
                if _contact_key(row.get("primary_email"))
                == _contact_key(lead.get("primary_email"))
            ),
            None,
        )
        if draft:
            draft.update(
                {
                    "whatsapp_phone": lead["whatsapp_phone"],
                    "company_name": lead.get("company_name", ""),
                    "contact_name": lead.get("contact_name", ""),
                    "template_name": template_name,
                    "template_language": template_language,
                    "message_preview": preview,
                    "approved_to_send": "false",
                }
            )
        else:
            draft = {
                "draft_id": str(uuid.uuid4()),
                "primary_email": lead.get("primary_email", ""),
                "whatsapp_phone": lead["whatsapp_phone"],
                "company_name": lead.get("company_name", ""),
                "contact_name": lead.get("contact_name", ""),
                "template_name": template_name,
                "template_language": template_language,
                "message_preview": preview,
                "approved_to_send": "false",
                "created_at": datetime.now(timezone.utc).isoformat(),
            }
            drafts.append(draft)
        _write_rows(WHATSAPP_DRAFTS_PATH, drafts, WHATSAPP_DRAFT_FIELDS)
        frontend_lead = _to_frontend_lead(lead, whatsapp_draft=draft)
    return {"lead": frontend_lead}


@app.delete("/api/whatsapp-drafts/{draft_id}")
def reject_whatsapp_draft(draft_id: str):
    with state_lock:
        drafts = _read_rows(WHATSAPP_DRAFTS_PATH)
        retained = [row for row in drafts if row.get("draft_id") != draft_id]
        if len(retained) == len(drafts):
            raise HTTPException(status_code=404, detail="WhatsApp draft not found.")
        _write_rows(WHATSAPP_DRAFTS_PATH, retained, WHATSAPP_DRAFT_FIELDS)
    return {"deleted": True}


@app.post("/api/whatsapp-drafts/{draft_id}/send")
def approve_and_send_whatsapp_draft(draft_id: str):
    if not whatsapp_agent.configuration_ready():
        raise HTTPException(
            status_code=503,
            detail="Configure Meta WhatsApp credentials, Graph API version, and approved template in the backend .env before sending.",
        )
    with state_lock:
        drafts = _read_rows(WHATSAPP_DRAFTS_PATH)
        draft = next((row for row in drafts if row.get("draft_id") == draft_id), None)
        if not draft:
            raise HTTPException(status_code=404, detail="WhatsApp draft not found.")
        lead = next(
            (
                row
                for row in _read_rows(LEADS_PATH)
                if _contact_key(row.get("primary_email"))
                == _contact_key(draft.get("primary_email"))
            ),
            None,
        )
        if not lead:
            raise HTTPException(status_code=404, detail="Lead not found.")
        try:
            recipient_phone = whatsapp_agent.validate_recipient(lead)
            current_preview = whatsapp_agent.template_preview(
                os.getenv("WHATSAPP_TEMPLATE_BODY", ""),
                lead.get("contact_name", ""),
                lead.get("company_name", ""),
            )
        except whatsapp_agent.WhatsAppAgentError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        if (
            draft.get("whatsapp_phone") != recipient_phone
            or draft.get("template_name")
            != os.getenv("WHATSAPP_TEMPLATE_NAME", "").strip()
            or draft.get("template_language")
            != os.getenv("WHATSAPP_TEMPLATE_LANGUAGE", "").strip()
            or draft.get("message_preview") != current_preview
        ):
            raise HTTPException(
                status_code=409,
                detail="WhatsApp draft or template settings changed. Prepare a fresh draft before sending.",
            )

        send_log = _read_rows(WHATSAPP_SEND_LOG_PATH)
        if any(
            (
                _contact_key(row.get("primary_email"))
                == _contact_key(lead.get("primary_email"))
                or row.get("whatsapp_phone") == recipient_phone
            )
            and row.get("status") in {"attempted", "sent", "delivered"}
            for row in send_log
        ):
            raise HTTPException(
                status_code=409,
                detail=(
                    "A WhatsApp message was sent or its delivery outcome is "
                    "uncertain for this lead. Check Meta before taking further action."
                ),
            )
        draft["approved_to_send"] = "true"
        _write_rows(WHATSAPP_DRAFTS_PATH, drafts, WHATSAPP_DRAFT_FIELDS)
        attempt = {
            "message_id": "",
            "primary_email": lead.get("primary_email", ""),
            "whatsapp_phone": recipient_phone,
            "status": "attempted",
            "sent_at": datetime.now(timezone.utc).isoformat(),
            "detail": "",
        }
        send_log.append(attempt)
        _write_rows(WHATSAPP_SEND_LOG_PATH, send_log, WHATSAPP_SEND_LOG_FIELDS)
        try:
            message_id = whatsapp_agent.send_template_message(
                os.getenv("WHATSAPP_ACCESS_TOKEN", "").strip(),
                os.getenv("WHATSAPP_PHONE_NUMBER_ID", "").strip(),
                os.getenv("WHATSAPP_GRAPH_API_VERSION", "").strip(),
                recipient_phone,
                draft["template_name"],
                draft["template_language"],
                lead.get("contact_name", ""),
                lead.get("company_name", ""),
            )
        except whatsapp_agent.WhatsAppAgentError as error:
            attempt["status"] = (
                "attempted" if error.may_have_been_sent else "failed"
            )
            attempt["detail"] = str(error)
            _write_rows(
                WHATSAPP_SEND_LOG_PATH, send_log, WHATSAPP_SEND_LOG_FIELDS
            )
            raise HTTPException(status_code=502, detail=str(error)) from error

        attempt["message_id"] = message_id
        attempt["status"] = "sent"
        _write_rows(WHATSAPP_SEND_LOG_PATH, send_log, WHATSAPP_SEND_LOG_FIELDS)
    return {"sent": True, "phone": recipient_phone, "message_id": message_id}


@app.post("/api/whatsapp/send-all", status_code=202)
def send_all_eligible_whatsapp(payload: BulkWhatsAppSendRequest):
    if not payload.confirm:
        raise HTTPException(
            status_code=400, detail="Explicit confirmation is required."
        )
    if not whatsapp_agent.configuration_ready():
        raise HTTPException(
            status_code=503,
            detail="Configure Meta WhatsApp credentials, Graph API version, and approved template in the backend .env before sending.",
        )
    try:
        whatsapp_agent.template_preview(
            os.getenv("WHATSAPP_TEMPLATE_BODY", ""), "", ""
        )
    except whatsapp_agent.WhatsAppAgentError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error

    with state_lock:
        leads = _read_rows(LEADS_PATH)
        send_log = _read_rows(WHATSAPP_SEND_LOG_PATH)
        recipient_emails = []
        seen_phone_numbers = set()
        for lead in leads:
            try:
                phone = whatsapp_agent.validate_recipient(lead)
            except whatsapp_agent.WhatsAppAgentError:
                continue
            if (
                phone in seen_phone_numbers
                or _whatsapp_contact_already_sent(send_log, lead, phone)
            ):
                continue
            seen_phone_numbers.add(phone)
            recipient_emails.append(lead.get("primary_email", ""))
        skipped = len(leads) - len(recipient_emails)

    if not recipient_emails:
        raise HTTPException(
            status_code=409,
            detail="No unsent leads with valid WhatsApp opt-in are available.",
        )

    with whatsapp_bulk_job_lock:
        running_job = next(
            (
                job
                for job in whatsapp_bulk_jobs.values()
                if job["status"] == "running"
            ),
            None,
        )
        if running_job:
            raise HTTPException(
                status_code=409,
                detail="A WhatsApp bulk send is already running.",
            )
        job_id = str(uuid.uuid4())
        job = {
            "job_id": job_id,
            "status": "running",
            "total": len(leads),
            "eligible": len(recipient_emails),
            "processed": skipped,
            "sent": 0,
            "skipped": skipped,
            "failed": 0,
            "uncertain": 0,
            "started_at": datetime.now(timezone.utc).isoformat(),
            "message": "WhatsApp bulk send started.",
        }
        whatsapp_bulk_jobs[job_id] = job
    future = whatsapp_bulk_job_executor.submit(
        _run_whatsapp_bulk_send, job_id, recipient_emails
    )
    future.add_done_callback(
        lambda completed: _complete_whatsapp_bulk_job(job_id, completed)
    )
    return dict(job)


@app.get("/api/whatsapp/send-jobs/{job_id}")
def get_whatsapp_send_job(job_id: str):
    with whatsapp_bulk_job_lock:
        job = whatsapp_bulk_jobs.get(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="WhatsApp send job not found.")
        return dict(job)


@app.post("/api/drafts/{draft_id}/send")
def approve_and_send_draft(draft_id: str):
    if not os.getenv("BREVO_API_KEY") or not os.getenv("BREVO_SENDER_EMAIL"):
        raise HTTPException(
            status_code=503,
            detail="Set BREVO_API_KEY and BREVO_SENDER_EMAIL in the backend .env before sending.",
        )
    with state_lock:
        drafts = _read_rows(DRAFTS_PATH)
        draft = next((row for row in drafts if row.get("draft_id") == draft_id), None)
        if not draft:
            raise HTTPException(status_code=404, detail="Draft not found.")
        draft["approved_to_send"] = "true"
        _write_rows(DRAFTS_PATH, drafts, DRAFT_FIELDS)
        mode = draft.get("outreach_type") or "opted_in"
        try:
            result = agent_workflows.build_send_graph(email_agent).invoke(
                {
                    "drafts": [draft],
                    "api_key": os.getenv("BREVO_API_KEY", ""),
                    "sender_email": os.getenv("BREVO_SENDER_EMAIL", ""),
                    "sender_name": os.getenv("BREVO_SENDER_NAME", ""),
                    "send_log_path": SEND_LOG_PATH,
                    "limit": 1,
                    "outreach_mode": mode,
                    "reply_to_email": os.getenv("BREVO_REPLY_TO_EMAIL", ""),
                }
            )
            sent = result["sent"]
        except email_agent.EmailAgentError as error:
            raise HTTPException(status_code=502, detail=str(error)) from error
        if sent != 1:
            raise HTTPException(
                status_code=409,
                detail="The email was not sent. Review eligibility, suppression, and send history.",
            )
    return {"sent": True, "email": draft["primary_email"]}


@app.post("/api/drafts/send-approved")
def send_approved_drafts(payload: BulkSendRequest):
    if not payload.confirm:
        raise HTTPException(
            status_code=400, detail="Explicit confirmation is required."
        )
    if not os.getenv("BREVO_API_KEY") or not os.getenv("BREVO_SENDER_EMAIL"):
        raise HTTPException(
            status_code=503,
            detail="Set BREVO_API_KEY and BREVO_SENDER_EMAIL in the backend .env before sending.",
        )
    with state_lock:
        drafts = [
            row
            for row in _read_rows(DRAFTS_PATH)
            if (row.get("approved_to_send") or "").strip().lower() == "true"
        ][: payload.limit]
        if not drafts:
            raise HTTPException(status_code=409, detail="No approved drafts to send.")
        sent = 0
        remaining = payload.limit
        for mode in ("opted_in", "permission_request"):
            batch = [row for row in drafts if row.get("outreach_type") == mode]
            if not batch or remaining <= 0:
                continue
            try:
                result = agent_workflows.build_send_graph(email_agent).invoke(
                    {
                        "drafts": batch[:remaining],
                        "api_key": os.getenv("BREVO_API_KEY", ""),
                        "sender_email": os.getenv("BREVO_SENDER_EMAIL", ""),
                        "sender_name": os.getenv("BREVO_SENDER_NAME", ""),
                        "send_log_path": SEND_LOG_PATH,
                        "limit": min(len(batch), remaining),
                        "outreach_mode": mode,
                        "reply_to_email": os.getenv("BREVO_REPLY_TO_EMAIL", ""),
                    }
                )
                count = result["sent"]
            except email_agent.EmailAgentError as error:
                raise HTTPException(
                    status_code=502,
                    detail=(
                        f"Bulk sending stopped after {sent} email(s). "
                        f"Check the send log before retrying. {error}"
                    ),
                ) from error
            sent += count
            remaining -= count
        if sent == 0:
            raise HTTPException(
                status_code=409,
                detail="No approved drafts passed recipient eligibility and duplicate-send checks.",
            )
    return {"sent": sent, "requested": len(drafts)}


@app.get("/api/monitoring")
def monitoring():
    with state_lock:
        send_rows = _read_rows(SEND_LOG_PATH)
        reply_rows = _read_rows(REPLY_EVENTS_PATH)
        inbound_receipts = _read_rows(INBOUND_RECEIPTS_PATH)
        provider_events = _read_rows(PROVIDER_EVENTS_PATH)
        lead_rows = _read_rows(LEADS_PATH)
    configuration = _webhook_configuration()
    events_by_message = {}
    for provider_event in provider_events:
        normalized_id = email_agent.normalize_message_id(
            provider_event.get("message_id", "")
        )
        if normalized_id:
            events_by_message.setdefault(normalized_id, []).append(provider_event)
    reply_time_by_email = {}
    for row in [*reply_rows, *inbound_receipts]:
        email = _contact_key(row.get("email"))
        received_at = row.get("received_at") or row.get("recorded_at", "")
        if email and received_at > reply_time_by_email.get(email, ""):
            reply_time_by_email[email] = received_at
    reply_emails = set(reply_time_by_email)

    def provider_status(event_name):
        return {
            "request": "Sent",
            "delivered": "Delivered",
            "opened": "Opened",
            "first_opening": "Opened",
            "proxy_open": "Opened",
            "unique_proxy_open": "Opened",
            "click": "Clicked",
            "soft_bounce": "Bounced",
            "hard_bounce": "Bounced",
            "spam": "Spam",
            "unsubscribed": "Unsubscribed",
            "invalid": "Bounced",
            "blocked": "Failed",
            "error": "Failed",
            "deferred": "Deferred",
        }.get(event_name, "Sent")

    events = []
    for row in reversed(send_rows):
        message_events = sorted(
            events_by_message.get(
                email_agent.normalize_message_id(row.get("message_id", "")), []
            ),
            key=lambda item: item.get("occurred_at", ""),
        )
        event_names = {item.get("event") for item in message_events}
        send_status = row.get("status", "Unknown")
        status = {
            "sent": "Sent",
            "attempted": "Attempted",
            "failed": "Failed",
            "unsubscribed": "Unsubscribed",
            "stop_followups": "Not interested",
            "hard_bounce": "Bounced",
            "spam": "Spam",
        }.get(send_status, send_status)
        if message_events:
            status = provider_status(message_events[-1].get("event", ""))
        replied = _contact_key(row.get("email")) in reply_emails
        timeline = [
            {
                "status": provider_status(item.get("event", "")),
                "date": item.get("occurred_at", ""),
                "event": item.get("event", ""),
                "reason": item.get("reason", ""),
            }
            for item in message_events
        ]
        if replied:
            timeline.append(
                {
                    "status": "Replied",
                    "date": reply_time_by_email.get(
                        _contact_key(row.get("email")), ""
                    ),
                    "event": "replied",
                }
            )
        events.append(
            {
                "id": row.get("draft_id")
                or row.get("message_id")
                or f"{row.get('email', '')}:{send_status}:{row.get('attempted_at', '')}",
                "company": row.get("company_name") or row.get("email") or "Unknown",
                "recipient": row.get("email", ""),
                "subject": row.get("subject", ""),
                "status": status,
                "date": row.get("sent_at") or row.get("attempted_at", ""),
                "opened": bool(
                    event_names
                    & {"opened", "first_opening", "proxy_open", "unique_proxy_open"}
                ),
                "clicked": "click" in event_names,
                "reply": "Replied" if replied else "Not tracked",
                "send_status": send_status,
                "message_id": row.get("message_id", ""),
                "timeline": timeline,
            }
        )
    suppressions = [
        {
            "email": row.get("email", ""),
            "reason": row.get("detail", "") or row.get("status", ""),
            "date": row.get("attempted_at", ""),
        }
        for row in reversed(send_rows)
        if row.get("status") in email_agent.SUPPRESSION_STATUSES
    ]
    now = datetime.now(timezone.utc)
    followups = []
    for item in _followup_candidates(
        send_rows,
        reply_rows,
        inbound_receipts,
        provider_events,
        lead_rows,
        now,
    ):
        if item["followup"]:
            followup_status = (
                "Sent"
                if item["followup"].get("status") == "sent"
                else "Attempted"
            )
            note = f"Follow-up {followup_status.lower()} for an opted-in contact."
        elif item["due"]:
            followup_status = (
                "Due"
                if configuration["ready"]
                else "Awaiting webhook setup"
            )
            note = (
                f"Due since {item['due_at'].isoformat()}."
                if configuration["ready"]
                else "No follow-up is sent until public event and reply tracking is ready."
            )
        else:
            followup_status = "Waiting"
            note = f"Due after two weekdays: {item['due_at'].isoformat()}."
        followups.append(
            {
                "id": item["original_id"],
                "company": item["original"].get("company_name")
                or item["email"],
                "recipient": item["email"],
                "status": followup_status,
                "note": note,
                "due_at": item["due_at"].isoformat(),
            }
        )
    followup_by_original = {item["id"]: item for item in followups}
    for event in events:
        followup = followup_by_original.get(event["id"])
        event["reply_tracking_available"] = configuration["inbound_webhook_ready"]
        event["followup_status"] = (
            followup["status"] if followup else "Not eligible or replied"
        )
        event["followup_note"] = (
            followup["note"] if followup else "No follow-up is planned for this send."
        )
    trends_by_date = {}
    for offset in range(6, -1, -1):
        day = (now.astimezone(INDIA_TIMEZONE).date() - timedelta(days=offset))
        date_key = day.isoformat()
        trends_by_date[date_key] = {
            "day": day.strftime("%a"),
            "sent": 0,
            "delivered": 0,
            "opened": 0,
            "clicked": 0,
            "bounced": 0,
        }
    for row in send_rows:
        sent_at = _parse_utc_datetime(
            row.get("sent_at") or row.get("attempted_at")
        )
        if sent_at and row.get("status") == "sent":
            day_key = sent_at.astimezone(INDIA_TIMEZONE).date().isoformat()
            if day_key in trends_by_date:
                trends_by_date[day_key]["sent"] += 1
    for row in provider_events:
        occurred_at = _parse_utc_datetime(row.get("occurred_at"))
        if not occurred_at:
            continue
        day_key = occurred_at.astimezone(INDIA_TIMEZONE).date().isoformat()
        day_trends = trends_by_date.get(day_key)
        if not day_trends:
            continue
        event_name = row.get("event")
        if event_name == "delivered":
            day_trends["delivered"] += 1
        elif event_name in {
            "opened",
            "first_opening",
            "proxy_open",
            "unique_proxy_open",
        }:
            day_trends["opened"] += 1
        elif event_name == "click":
            day_trends["clicked"] += 1
        elif event_name in {"soft_bounce", "hard_bounce", "invalid"}:
            day_trends["bounced"] += 1
    return {
        "events": events,
        "replies": len(reply_emails),
        "suppressions": suppressions,
        "metrics_available": bool(provider_events),
        "event_webhook_ready": configuration["event_webhook_ready"],
        "provider_events_available": bool(provider_events),
        "reply_tracking_available": configuration["inbound_webhook_ready"],
        "followup_automation_ready": configuration["ready"],
        "followup_setup": configuration["missing"],
        "followups": followups,
        "trends": list(trends_by_date.values()),
        "note": (
            "Brevo events have been received."
            if provider_events
            else (
                "The event webhook is configured but has not received an event yet."
                if configuration["event_webhook_ready"]
                else "Brevo event tracking requires a public HTTPS backend and event webhook token."
            )
        ),
    }


@app.post("/webhooks/brevo/events/{token}", status_code=202)
async def receive_brevo_event(token: str, request: Request):
    configured_token = os.getenv("BREVO_EVENT_WEBHOOK_TOKEN", "")
    if len(configured_token) < 32 or not hmac.compare_digest(
        token, configured_token
    ):
        raise HTTPException(status_code=404, detail="Not found.")
    body = await request.body()
    if len(body) > 512 * 1024:
        raise HTTPException(status_code=413, detail="Webhook payload is too large.")
    try:
        payload = json.loads(body)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise HTTPException(status_code=400, detail="Expected a JSON payload.") from error
    try:
        added = email_agent.record_brevo_events(payload, PROVIDER_EVENTS_PATH)
        items = payload if isinstance(payload, list) else [payload]
        for item in items:
            suppression_status = {
                "hard_bounce": "hard_bounce",
                "invalid": "hard_bounce",
                "spam": "spam",
                "unsubscribed": "unsubscribed",
            }.get(email_agent.normalize_brevo_event_name(item.get("event")))
            if suppression_status:
                email_agent.add_suppression(
                    item.get("email", ""),
                    SEND_LOG_PATH,
                    detail=f"Brevo event: {item.get('event', '')}",
                    status=suppression_status,
                )
    except email_agent.EmailAgentError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    return {"accepted": True, "recorded": added}


@app.post("/webhooks/brevo/inbound/{token}", status_code=202)
async def receive_brevo_inbound(token: str, request: Request):
    configured_token = os.getenv("BREVO_INBOUND_WEBHOOK_TOKEN", "")
    if len(configured_token) < 32 or not hmac.compare_digest(
        token, configured_token
    ):
        raise HTTPException(status_code=404, detail="Not found.")
    body = await request.body()
    if len(body) > 5 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Webhook payload is too large.")
    try:
        payload = json.loads(body)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise HTTPException(status_code=400, detail="Expected a JSON payload.") from error
    if not isinstance(payload, dict) or not isinstance(payload.get("items"), list):
        raise HTTPException(
            status_code=400,
            detail="Expected a Brevo payload with an items list.",
        )
    try:
        with state_lock:
            email_agent.record_inbound_receipts(
                payload["items"], INBOUND_RECEIPTS_PATH
            )
    except email_agent.EmailAgentError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    api_key = os.getenv("OPENAI_API_KEY", "")
    if not api_key:
        raise HTTPException(
            status_code=503,
            detail=(
                "The inbound message was recorded safely, but reply processing "
                "requires OPENAI_API_KEY in the backend .env."
            ),
        )
    try:
        result = agent_workflows.build_inbound_reply_graph(email_agent).invoke(
            {
                "items": payload["items"],
                "api_key": api_key,
                "model": os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
                "send_log_path": SEND_LOG_PATH,
                "reply_drafts_path": OUTPUT / "email_reply_drafts.csv",
                "reply_events_path": REPLY_EVENTS_PATH,
            }
        )
        processed = result["processed"]
    except email_agent.EmailAgentError as error:
        logger.exception("Could not process Brevo inbound email.")
        raise HTTPException(
            status_code=500, detail="Inbound email processing failed."
        ) from error
    return {"accepted": True, "processed": processed}


@app.api_route(
    "/{frontend_path:path}",
    methods=["GET", "HEAD"],
    include_in_schema=False,
)
def serve_frontend(frontend_path: str):
    if frontend_path == "api" or frontend_path.startswith("api/"):
        raise HTTPException(status_code=404, detail="Not found.")
    if frontend_path == "webhooks" or frontend_path.startswith("webhooks/"):
        raise HTTPException(status_code=404, detail="Not found.")

    frontend_root = FRONTEND_DIST.resolve()
    requested_file = (frontend_root / frontend_path).resolve()
    try:
        requested_file.relative_to(frontend_root)
    except ValueError as error:
        raise HTTPException(status_code=404, detail="Not found.") from error
    if requested_file.is_file():
        return FileResponse(requested_file)

    index_file = frontend_root / "index.html"
    if not index_file.is_file():
        raise HTTPException(
            status_code=503,
            detail="Frontend assets are missing. Build them with npm --prefix frontend run build.",
        )
    return FileResponse(index_file)


@app.on_event("shutdown")
def shutdown_executor():
    followup_stop_event.set()
    if followup_thread and followup_thread.is_alive():
        followup_thread.join(timeout=2)
    job_executor.shutdown(wait=False, cancel_futures=True)


@app.on_event("shutdown")
def shutdown_mongodb():
    """Close MongoDB when FastAPI stops."""
    close_mongodb_connection()
    app.state.mongodb = None
