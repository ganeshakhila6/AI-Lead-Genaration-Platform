# Lead generation and email workflow

## Project structure

- `backend/` — FastAPI API, campaign-brief extraction, lead discovery, email
  workflows, and OpenAI usage tracking.
- `frontend/` — React/Vite dashboard and browser-facing services/components.
- `data/` — generated leads, drafts, send logs, and webhook audit files.
- `logs/` — local API, runtime, and debug logs.
- `tests/` — backend unit and API tests.
- `.env` — local secrets and provider configuration; keep it private.

## Run the connected dashboard

The React/Vite dashboard is built as static files and served directly by
FastAPI. Build the frontend and start the combined app from the project root:

```powershell
npm --prefix frontend run build
python -m uvicorn backend.api:app --host 0.0.0.0 --port 5173
```

Open `http://localhost:5173` on this computer. Both the frontend and API are
available on this single port. To open it from another device on the same
network, use this computer's LAN IPv4 address: `http://<LAN-IP>:5173`. Allow
Python/Uvicorn through Windows Firewall when prompted. Re-run the frontend
build after changing frontend source files.
For frontend hot reload during development, you can instead run the Vite
development server on port 5173 and FastAPI on port 8000 in two terminals:

```powershell
# Terminal 1 - backend API
python -m uvicorn backend.api:app --host 0.0.0.0 --port 8000

# Terminal 2 - Vite frontend
npm --prefix frontend run dev -- --host 0.0.0.0 --port 5173
```

Vite proxies `/api` and `/webhooks` requests to FastAPI in this development
mode. Demo data is off by default; set
`VITE_USE_DEMO_DATA=true` to explicitly use the illustrative browser-only data.

Upload a DOCX, PDF, or JPEG campaign brief describing the offering and ideal
customers. The brief drives search-query generation, lead qualification, and
email drafts, and is saved with each discovered lead for later drafting. The
India state/city selectors and optional targeting prompt narrow the search.
The requested lead count is a target; the discovery status reports qualified
results separately from all leads stored in the workspace. Each successful
discovery replaces the active lead list with that run's results; older leads
are not merged into the dashboard. CSV/XLSX files can also be imported as
existing contacts, but those contacts need campaign-brief context before drafts
can be generated. The FastAPI service uses CSV audit files and enforces consent,
suppression, approval, and duplicate-send checks.
When generating leads, enter a search keyword (for example, `interior` or
`music`). It is used in the search and saved with the leads as their category.
The Generated Leads tab can filter by those categories. Older and imported
leads without a keyword appear under Uncategorized. Phone numbers are static
until Edit is clicked; save changes to mark an updated number with `(edited)`.
The Phone Call Feedback field is also saved with each lead. Create named groups
in Generated Leads, select one or more company checkboxes, and use **Add to
group** to choose where to assign them. Leads without an email address show
**No email** and cannot be selected or added. Select a group to view its
members, remove individual leads from that group, or open **Send email** to
compose one shared message for all eligible members. The content is sent
unchanged, with separate recipient deliveries to protect addresses and
preserve each person's consent and unsubscribe checks. Skipped recipients are
reported. Group names and assignments are stored in `data/lead_groups.csv`.
Lead discovery uses brief- and location-derived web searches plus Google Maps
listings, so a prospect can be included even when Maps does not list a website.
Matching public search results (including directory listings) are checked for
contact details; directory pages are not treated as the prospect's official
website. Email collection checks search-result snippets, public website pages
and metadata, structured data, mail links, Maps results, and matching directory
listings. When researching a prospect, it also searches two pages of matching
public contact results and crawls matching official or supported directory
pages. Email extraction also normalizes public obfuscations such as
`name at example dot com`, decodes Cloudflare-protected email addresses, and
accepts long, compound, and punycode domain extensions. Fetch failures such as
TLS certificate errors are reported rather than bypassed. Emails are
syntax-checked, deduplicated, ranked, and stored with their source URLs; this
does not verify mailbox deliverability.
Company names prefer structured data and visible page branding or legal names
over generic homepage labels and keyword-heavy SEO titles. Phone-only listings
are retained, but email-draft actions are unavailable until an email address
is found. Phone extraction supports international calling codes, including
parenthesized codes and common Unicode spacing and dash characters. Results are
conservatively deduplicated using place IDs, website
domains, contact details, and exact name/address matches. The export includes
source URLs for the company name, email, and phone, along with Maps listing
URLs and the listed address when available. Missing contact details remain
blank rather than being generated. Public listing details can still be stale
or misattributed; review the source before outreach.
Opted-in campaign email still requires documented consent fields; contacts
without verified opt-in are drafted through the separate initial
permission-request path and require `BREVO_REPLY_TO_EMAIL`.

The WhatsApp panel lets you review and send a Meta-approved template to one
lead. The lead bulk toolbar also has a confirmed **Send all WhatsApp** action;
it runs in the background and targets all currently eligible leads. Both paths
require a dedicated `whatsapp_phone` in E.164 format plus
`whatsapp_opt_in=true`, `whatsapp_consent_evidence`, and a timezone-aware
`whatsapp_consent_timestamp` in the imported CSV/XLSX. A public phone number or
email consent is not WhatsApp opt-in. To add consent for an existing lead,
import a row with the same email address and the WhatsApp fields; the import
merges it into that lead. Configure `WHATSAPP_ACCESS_TOKEN`,
`WHATSAPP_PHONE_NUMBER_ID`, a currently supported
`WHATSAPP_GRAPH_API_VERSION`, `WHATSAPP_TEMPLATE_NAME`, and
`WHATSAPP_TEMPLATE_LANGUAGE` in the backend `.env`. The approved template must
have two body placeholders, `{{1}}` for the contact name and `{{2}}` for the
company name; set `WHATSAPP_TEMPLATE_BODY` to its matching text for the review
preview. Keep the access token private. The app does not create or approve
Meta templates or send messages without an explicit user action. Incoming
WhatsApp replies are not handled.

The API is intended for local development and requires a login for dashboard
and data endpoints. Brevo webhooks use their own token authentication. The
`0.0.0.0` binding allows trusted devices on the same LAN to reach it; do not
expose it directly to the public internet. Live Brevo metrics and automatic follow-ups remain unavailable until
the application is deployed behind a secured, publicly reachable HTTPS
configuration and both webhook types are working.

`leadscode.py` discovers and qualifies prospects using an uploaded campaign
brief. `email_agent.py` prepares AI-assisted drafts using the brief saved with
each lead, sends only manually reviewed
messages through separate opted-in and initial permission-request paths, and
processes replies received through Brevo inbound parsing. Replies are
classified and saved as drafts; the agent never sends replies automatically.
`whatsapp_agent.py` sends Meta-approved WhatsApp templates only to leads with
separately recorded WhatsApp opt-in, with per-lead review or explicit bulk
confirmation.
LangGraph workflows orchestrate lead discovery, draft generation, sending, and
inbound reply processing. The existing email agent remains responsible for
consent validation, suppression checks, human approval, duplicate prevention,
and Brevo delivery.

## Setup

1. Install the packages with `python -m pip install -r requirements.txt`.
2. Copy `.env.example` to `.env` and set your Serper, OpenAI, and Brevo
   credentials. The current API workflows use CSV files, so they can start
   without MongoDB; if MongoDB is configured but unreachable, startup continues
   with a warning. Configure a sender address verified in Brevo. For WhatsApp,
   configure the Meta Cloud API credentials and an approved template as
   described above. For local development, keep webhook and automatic-follow-up
   settings disabled.
    The marketing demo login is `marketing@demo.local` with password
    `WelcomeDemo2026!` for local testing. Configure the HR login with private
    values for `HR_DEMO_LOGIN_USERNAME` and `HR_DEMO_LOGIN_PASSWORD` in `.env`;
    do not add HR credentials to shared documentation. Replace shared test
    credentials before allowing other devices or users to access the app. Set
    `LOGIN_SESSION_SECRET` to a random secret when running multiple backend
    workers so signed login sessions remain valid across workers.
   The HR dashboard searches public, Google-indexed LinkedIn profile results
   from a job title, description, optional city, and experience range. Results
   are limited to profiles whose indexed title or snippet explicitly shows
   Open to Work; when a city or experience range is entered, the indexed result
   must include matching evidence. Set both
   `SERPER_API_KEY` and `OPENAI_API_KEY` in `.env`; Serper provides search
   results and OpenAI extracts role terms and ranks the result snippets. The
   search returns profile links and indexed snippets without scraping LinkedIn
   pages. Attachments in the HR form are not uploaded or included in search;
   paste the job description into the text field.
   To show live organization-level OpenAI requests, token usage, and costs in
   the sidebar, optionally set an OpenAI Admin API key as
   `OPENAI_ADMIN_KEY`. Keep this key on the backend only. Without it, the
   sidebar shows local response-token tracking.
3. Generate leads from a campaign brief with:

   ```powershell
   python -m backend.leadscode --brief .\campaign.docx --targeting-prompt "Location: Austin, Texas."
   ```

   The brief can be DOCX, PDF, or JPEG. The optional targeting prompt adds
   criteria or a location; it does not replace the brief.
4. Choose the appropriate email path below. The initial permission-request
   path does not require existing opt-in evidence; it sends one reviewed
   introduction asking whether the recipient wants more information.

The lead finder collects publicly listed contact information; that does not
establish marketing consent. The normal opt-in campaign path requires
`consent_evidence`, a timezone-aware ISO 8601 `consent_timestamp`, and a
recipient-specific HTTPS unsubscribe mechanism. The separate permission-request
path does not presume consent and uses an inbound reply address for opt-outs.

If any provider credentials were previously stored in source files or example
configuration, revoke and regenerate them before reuse. Replacing the local
values does not invalidate previously exposed credentials.

Generate a webhook token locally rather than committing it:

```powershell
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

## Existing opt-in: draft, review, send

For contacts who have explicitly opted in, record the evidence and timestamp
in `data/leads.csv` and provide a recipient-specific working HTTPS
`unsubscribe_url`. Generate drafts using a clear business requirement:

```powershell
python -m backend.email_agent draft --business-requirement "Explain the relevant benefits from the campaign brief."
```

Review `data/email_drafts.csv` for accuracy and tone, then change
`approved_to_send` to `true` only for messages approved for sending. The send
command requires a deliberate confirmation flag and is capped at 50 recipients
per run (20 by default):

```powershell
python -m backend.email_agent send --confirm-send
```

## Initial B2B permission request

For a one-time initial introduction to a relevant business contact, the app
can draft without `contact_consent`, `consent_evidence`,
`consent_timestamp`, or a per-recipient HTTPS unsubscribe link. It still
requires an available reply inbox, asks whether the recipient would like more
information rather than assuming consent, uses the configured sender in the
From field, includes reply-to-unsubscribe instructions, checks the suppression
list, and requires manual review and an explicit initial-outreach send flag.
Applicable email rules depend on the recipients' location and circumstances;
use this only where your outreach is permitted.

Set `BREVO_REPLY_TO_EMAIL` to an address on the inbound-parsing domain that
you configure below, then draft:

```powershell
python -m backend.email_agent draft --permission-request --business-requirement "Introduce the offering described in the campaign brief and ask whether they would like more information."
```

Review `data/email_drafts.csv` and set `approved_to_send` to `true` only for
the exact messages you approve. Then explicitly send the initial drafts:

```powershell
python -m backend.email_agent send --initial-outreach --confirm-send
```

The app allows at most one initial-outreach attempt per email address. It uses
`BREVO_REPLY_TO_EMAIL` for replies and `List-Unsubscribe`; a recipient can
reply with "unsubscribe", which the inbound webhook records in the suppression
log. Do not send initial messages until that reply address is configured and
working. To add a known opt-out manually:

```powershell
python -m backend.email_agent unsubscribe owner@example.com
```

Customer-reply drafts made by inbound parsing also require human approval and
must be sent in their separate mode:

```powershell
python -m backend.email_agent send --drafts data/email_reply_drafts.csv --customer-replies --confirm-send
```

All sends go individually through Brevo's transactional email API, are capped
per run, and are recorded in `data/email_send_log.csv`. An attempted draft
is not automatically retried, to avoid duplicate sends when a network failure
leaves delivery uncertain.

## Receive customer replies through Brevo

Brevo Inbound Parsing requires a verified receiving subdomain that differs
from the sending domain (for example, `reply.example.com`). Configure its MX
records as documented by Brevo (`inbound1.sendinblue.com`, priority 10, and
`inbound2.sendinblue.com`, priority 20), then create an inbound webhook using
event `inboundEmailProcessed`, that receiving domain, and the HTTPS URL:

```text
https://YOUR_PUBLIC_HOST/webhooks/brevo/inbound/YOUR_BREVO_INBOUND_WEBHOOK_TOKEN
```

For Brevo's webhook API, the relevant configuration has this shape:

```json
{
  "type": "inbound",
  "events": ["inboundEmailProcessed"],
  "url": "https://YOUR_PUBLIC_HOST/webhooks/brevo/inbound/YOUR_BREVO_INBOUND_WEBHOOK_TOKEN",
  "domain": "reply.example.com",
  "description": "Customer replies"
}
```

The FastAPI application above receives the webhook on its configured port
(5173 in the combined local setup).
Configure a public HTTPS reverse proxy to forward the webhook path to this
local service; do not expose the development machine directly:

```powershell
python -m uvicorn backend.api:app --host 127.0.0.1 --port 5173
```

The receiver matches `InReplyTo` to a previously sent Brevo message and checks
that the sender is the original recipient. Unmatched messages are not sent to
the AI or answered. Valid inbound sender addresses are durably recorded in
`data/email_inbound_receipts.csv` before AI processing, so an AI processing
failure cannot be mistaken for "no reply" by the follow-up worker. Replies and
analysis are recorded in `data/email_reply_events.csv`; response drafts are written to
`data/email_reply_drafts.csv` with `approved_to_send=false`. Review them, set
approval to `true` only after a human check, and send with:

```powershell
python -m backend.email_agent send --drafts data/email_reply_drafts.csv --customer-replies --confirm-send
```

Unsubscribe requests immediately enter the persistent suppression log and do
not produce a reply draft. "Not interested" also stops future sends; requested
follow-ups in customer replies are recorded but are not scheduled automatically.
Out-of-office replies do not receive a response. Demo/meeting requests are
marked for human attention.

## Brevo event tracking and automatic follow-ups

The transactional-event receiver records Brevo `request`, `delivered`,
`opened`, `first_opening`, `proxy_open`, `unique_proxy_open`, `click`,
`soft_bounce`, `hard_bounce`, `spam`, `unsubscribed`, `invalid`, `blocked`,
`error`, and `deferred` events in
`data/brevo_transactional_events.csv`. Repeated webhook deliveries are
deduplicated. Delivery events are matched to sends by Brevo `message-id`;
hard bounces, invalid addresses, spam reports, and unsubscribes are added to
the suppression log.

Deploy the backend behind a secured HTTPS endpoint before configuring webhooks.
Dashboard and data API endpoints require the configured login. Restrict access
at the deployment proxy/firewall and allow Brevo callbacks only to the webhook
paths; webhook routes continue to use their dedicated bearer-in-path tokens.
Set `BREVO_WEBHOOK_PUBLIC_URL`
to the public HTTPS base URL, then create a random
`BREVO_EVENT_WEBHOOK_TOKEN` and register this URL in Brevo's transactional
webhook settings, selecting the event types above:

```text
https://YOUR_PUBLIC_HOST/webhooks/brevo/events/YOUR_BREVO_EVENT_WEBHOOK_TOKEN
```

Use the inbound-parsing setup above for replies, with a separate
`BREVO_INBOUND_WEBHOOK_TOKEN`. Both tokens must be at least 32 characters.
Keep tokens out of source control and configure reverse-proxy access logs not
to record token-bearing webhook paths. Confirm both webhook types work and
check `/api/health` for `brevo_event_webhook` and `inbound_webhook` readiness.

Automatic follow-ups are opt-in only and remain gated until both webhooks,
public HTTPS URL, Brevo send credentials, and OpenAI inbound-reply processing
are ready. Verify both callbacks in Brevo and receive test events/replies
before explicitly setting `BREVO_AUTOMATIC_FOLLOWUPS=true`; tokens alone do
not prove that Brevo is delivering webhooks. The worker checks every five
minutes and sends at most one follow-up at the next check, no earlier than two
weekdays after a successful opted-in send (weekends are skipped; public
holidays are not). It uses the original reviewed email and unsubscribe URL.
Permission requests are never repeated. Any recorded reply, suppression,
bounce, spam report, invalid address, or missing/invalid consent data prevents
the follow-up. The worker does not infer “no reply” when inbound tracking is
unavailable. Check the monitoring dashboard and `/api/health` before enabling
the setting.

Protect the webhook token and the generated CSV files. Configure access logs at
the reverse proxy so the token-bearing URL path is not retained in clear text.
Do not expose the development machine directly to the internet.
