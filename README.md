# Bhairav-AI

Bhairav-AI is a human-governed assistant platform built around a supervisor
agent, specialist agents, tools, and hybrid memory. Consequential actions are
designed to pause for human approval.

## Quickstart

Prerequisites: Docker with Compose, `uv`, Node.js, and `pnpm`. For Windows,
see the [Windows development setup](docs/WINDOWS_DEVELOPMENT_SETUP.md).

```sh
cp .env.example .env
# Add provider credentials to .env when using live model providers.
make install
make dev
```

The Compose stack publishes the API on port `8000`, the web client on port
`3000`, PostgreSQL on port `5434` (container port `5432`), and Redis on port
`6379`. Use `make
docker-down` to stop the stack. The API and web build contexts become available
from the application source in `apps/api/` and `apps/web/`.

## Architecture overview

The system follows the dependency direction **Controllers → Services → Agents
→ Infrastructure**. Controllers handle transport concerns, services coordinate
use cases, agents perform bounded reasoning, and infrastructure adapts storage,
model providers, telemetry, and tools. Imports must not flow backwards through
these layers.

The LangGraph supervisor routes requests to specialist agents. Memory combines
semantic retrieval with relational metadata and recency. A human-in-the-loop
approval checkpoint gates consequential tool actions. See
[docs/architecture.md](docs/architecture.md) and the [architecture decision
records](docs/adr/).

## Development commands

Run `make help` for the available shortcuts:

```sh
make install
make dev
make migrate
make test
make lint
make typecheck
make seed
make docker-down
```

Python commands use `uv`; web commands use `pnpm`. The API source and
migrations are under `apps/api/`, and the Next.js client is under `apps/web/`.

To run the API from the repository root, use:

```sh
uv run --project apps/api uvicorn --app-dir apps/api src.main:app --reload --host 127.0.0.1 --port 8000
```

To run the web client locally, use `corepack pnpm --dir apps/web dev`. The
launcher clears stale Next.js build output and prevents a second local dev
server from sharing the same build directory. If port `3000` is already
occupied, stop that server before starting the web client.

## Configuration

Copy `.env.example` to `.env`. The example documents required and optional
settings. Keep real credentials out of version control. `MOCK_MODE=true`
supports development without live model-provider calls where the application
supports mock adapters.

For live multi-agent chat, set `MOCK_MODE=false`, `OPENAI_API_KEY`, and
`TAVILY_API_KEY` in `apps/api/.env`. Apply database scope changes with
`cd apps/api && uv run alembic upgrade head`, then restart the API.
Set `VOICE_MODEL_WARMUP=false` on memory-constrained hosts to defer loading the
voice models until a voice-authentication request needs them.

## Phone sign-up and Owner controls

The Owner can manage public accounts and the phone-verification policy at
`/owner/users`. `REQUIRE_PHONE_OTP` defaults to `false`; the saved Owner policy
overrides that default. With `MOCK_MODE=true` and a development environment,
the phone OTP endpoint returns a test code to the local public-login page.
Production SMS delivery requires valid Twilio credentials.

At `/owner/settings`, the Owner can edit the agent identity and colors, upload a
logo and favicon, and enable paid image generation for public users. Uploads are
stored in the `branding_data` Docker volume; apply migrations before using these
controls. Paid image generation also requires an available paid provider, such
as configured Cloudflare or OpenAI credentials. Passkeys can be registered or
removed under `/owner/profile`.

The API requires PostgreSQL through `postgresql+asyncpg`; SQLite URLs are
rejected. For local OTP verification, start the Compose stack with
`MOCK_MODE=true`, enable OTP under `/owner/users`, then create an account with an
E.164 phone number at `/public-login` and enter the development test code.

Phase 7 adds finance, research, operations, personal-assistant, and verification
specialists. Ask for a budget/ROI calculation to exercise Finance and its safe
calculator; ask for current market or competitor research to exercise Research
and Tavily; ask for an inventory or SOP workflow to exercise Operations.
Finance responses are sent through the Verification Agent before returning.
Email actions remain behind the existing approval interrupt.

## Multi-tenant administration and observability

The initial setup creates the default tenant and assigns its first user the
OWNER role. Owners can create tenants; Owners and Admins can invite users with
ADMIN, MANAGER, MEMBER, or VIEWER access. The OWNER role is never assignable
through invitations. Tenant selection updates the HttpOnly session token, and
tenant-owned database rows are protected by PostgreSQL row-level security.

Apply database changes with `cd apps/api && uv run alembic upgrade head`.
The newest migration adds an optional tenant domain and a tenant-isolated
`execution_traces` table. Chat requests record agent routing, tool input/output
and latency, and model prompts/responses with token usage and an estimated cost
when the model's pricing is known. Prompts and responses can contain sensitive
business data, so restrict audit access to trusted Owners and Admins.
Configure `OTEL_EXPORTER_OTLP_ENDPOINT` to export OpenTelemetry spans to an
OTLP/HTTP collector; if unset, traces remain available from the database API.

Owners and Admins can view recent traces at `GET /api/v1/audit/traces` and in
the Audit page. Completed business conversations are summarized asynchronously
into episodic memory with tenant, participant, and timestamp metadata, even
when no business ID is selected. Tenant-wide memories can inform chats across
businesses in that same tenant; business-specific memories remain scoped to
their business. All memory search is constrained to the active tenant.

To check tenant isolation, create two tenants, invite a user to only one, then
switch between tenants using the top-bar selector. The user should only be able
to access the selected tenant's conversations, approvals, memories, and traces.

## Public SaaS and personal deployment modes

`DEPLOYMENT_MODE` defaults to `personal`, preserving the existing Super CEO
setup, login, and integrations. To run the public SaaS version, set
`DEPLOYMENT_MODE=saas` in the root `.env`, add a comma-separated
`SAAS_ADMIN_EMAILS` allowlist, apply migrations with `make migrate`, and
restart the stack with `make dev`. Users can then create accounts at `/signup`;
each signup gets a private tenant whose ID matches the user's ID. Unauthenticated
visitors to `/` are sent to the public `/landing` page.

Tenant-owned rows use PostgreSQL RLS with `FORCE ROW LEVEL SECURITY` and the
transaction-local `app.current_tenant` setting. SaaS administrators must use a
dedicated allowlisted account and can view aggregate tenant counts only; their
role cannot access tenant APIs. SaaS mode hides the ERP UI and disables ERP,
Google, finance, and Twilio tools and ERP routes. The Billing page reports
model-reported usage against a 100,000-token monthly Free plan limit. Stripe
checkout is not configured, so upgrades are not available in this release.

To switch back, set `DEPLOYMENT_MODE=personal` and restart the API and web
services. The mode switch does not rewrite tenant data; the existing personal
instance remains in its existing tenant.

In personal mode, `/landing` provides a separate public assistant while the
Super CEO dashboard remains behind verified owner authentication. Anonymous
chat is rate-limited to three requests per minute per client IP and is processed
with request-scoped in-memory state; its messages are not saved. Public signups
receive an isolated `MEMBER` tenant with only web search, image generation,
sandboxed code execution, and document conversion enabled. Their authenticated
chat history is tenant-scoped and saved; they cannot access the owner's private
pages, memory, or integrations.

Requests whose `X-Tenant-ID` does not match the tenant claim in the session are
rejected; switch tenants through the UI so the session token is updated too.

## Phase 17: ERP, digital life, and monitoring

The Vaidyavihar adapter reads `ERP_API_BASE_URL` from `apps/api/.env` and
receives a tenant-scoped, one-hour bearer token from the ERP connection UI.
Tokens are encrypted before storage in Redis and expire automatically. Patient
names and phone numbers are masked by default; only the OWNER/ADMIN
patient-record tool can request unmasked details explicitly.

## Phase 20: Live ERP connection

Owners and Admins can connect the Vaidyavihar AI Control Center token from the
ERP Connection control in the top bar. The token is stored encrypted per tenant in
Redis for one hour and never written to logs or the database. The status view
shows the remaining Redis TTL; after expiration, ERP reads ask the user to
generate a replacement token. Live reads use the configured
`ERP_API_BASE_URL` (defaults to `https://vaidyavihar.com/api/ai`) for patient
insights, inventory and supply chain, and compliance and legal. Existing
patient, staff, financial, and outlet reads remain available.

To test the connection, sign in as an Owner/Admin, open **ERP Connection** in
the top bar, paste a current one-hour token, and choose **Connect**. Verify the
connected status and expiry countdown, then ask Chat for patient insights,
inventory status, or compliance updates. Try “Update payroll status” or
“Approve inventory” to verify that the request creates a pending approval;
approval records the human decision, but does not make an ERP write because
write endpoints are not configured in this integration.

Google Workspace uses OAuth2 refresh-token requests (no MCP server or extra
Python package). Configure `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, and
`GOOGLE_REFRESH_TOKEN` locally. Enable Gmail API and Google Calendar API in
Google Cloud Console, configure the OAuth consent screen, create an OAuth
client, and grant the account these scopes:

- `https://www.googleapis.com/auth/gmail.readonly`
- `https://www.googleapis.com/auth/gmail.send`
- `https://www.googleapis.com/auth/calendar.readonly`
- `https://www.googleapis.com/auth/calendar.events`

Use Google's OAuth 2.0 Playground or a local OAuth consent flow with that client
to authorize the account and exchange the authorization code for a refresh
token. Store the client secret and refresh token only in `apps/api/.env`; never
commit them. If any OAuth value is missing, Gmail and Calendar read tools return
deterministic mock data and no external email/event is sent or created. Gmail
sends and Calendar event creation are high-risk actions and require approval.

Monitoring records are tenant-scoped and disabled by default. Apply the
migration with `cd apps/api && uv run alembic upgrade head`, then sign in as an
Owner/Admin and enable **24/7 Monitor** on the dashboard. The worker checks
enabled tenants every 20 minutes and emits a daily summary after 08:00 in the
configured tenant timezone. Critical alerts are capped at three per category
per local day. Alert delivery is in-app; external email alerts are marked as
requiring approval and are not sent automatically. Set `MONITOR_ALERT_EMAIL` to
stage a Gmail alert draft in the existing approval workflow when critical alerts
are created; Gmail credentials are still required to deliver after approval.

WhatsApp is local-mock-only by default. For local testing, keep
`WHATSAPP_MOCK_MODE=true`, set `META_VERIFY_TOKEN`, and bind
`WHATSAPP_TENANT_ID` and `WHATSAPP_USER_ID` to an existing tenant and
Owner/Admin user. For production, create a Meta App, configure its WhatsApp
Business Cloud API webhook, set the App ID in Meta, configure the callback URL
`https://<public-host>/api/v1/webhooks/whatsapp` (for local development, expose
the API with an HTTPS tunnel such as ngrok), and set `META_VERIFY_TOKEN`,
`META_APP_SECRET`, `WHATSAPP_ACCESS_TOKEN`, and `WHATSAPP_PHONE_NUMBER_ID`.
Set `WHATSAPP_MOCK_MODE=false` only after verifying the callback signature and
business phone setup. Outbound WhatsApp messages always require approval.
Inbound messages create tenant-scoped notifications; configured VIP numbers are
flagged HIGH PRIORITY and trigger a reply draft that remains pending in the
approval workflow. The `vip_contacts` table is ready for an Admin UI, but VIP
management UI is not included in this phase.

The dashboard overview polls every 60 seconds. Try asking the assistant
“Show Vaidyavihar outlet performance”, “Summarize my unread Gmail”, or “What is
on my calendar today?” to exercise ERP and Digital Life routing. With provider
credentials absent, responses are labelled mock data. Test inbound webhook
verification with `GET /api/v1/webhooks/whatsapp?hub.mode=subscribe&hub.verify_token=<META_VERIFY_TOKEN>&hub.challenge=test`,
then POST a Meta-shaped message payload from localhost in mock mode.

## Document uploads, artifacts, and chat history

Apply migrations with `make migrate` before starting the API. In the Chat page,
select a business, use the three-dot menu to upload a PDF, DOCX, PPTX, XLSX, or
CSV, and wait for the indexing status to complete. Ask a question about the
document to exercise tenant-scoped retrieval. Use the same menu to request a
graph or presentation; creator execution requires `E2B_API_KEY` and runs in a
temporary sandbox with network access disabled. Chat history appears in the
history panel; selecting an entry reloads its messages and deleting it removes
the conversation and its graph checkpoint.

CSV and XLSX uploads are retained in tenant-, user-, and conversation-scoped
Redis keys for 24 hours so the Tech & Data Agent can run read-only DuckDB
queries against them. Ask for an analysis of an uploaded file; the available
filename and dataset ID are provided to the agent automatically. Rebuild the
E2B template after changing its packages with
`cd apps/api && uv run python scripts/build_e2b_template.py`.

## Content generation

Set `E2B_API_KEY` and `E2B_TEMPLATE=bhairav-content-pipeline` in the API
environment, then build the isolated template with
`cd apps/api && uv run python scripts/build_e2b_template.py`. It contains
ffmpeg, Manim, MoviePy, python-pptx, matplotlib, pandas, and Plotly; generated
code runs with outbound network access disabled. Image creation also requires
`OPENAI_API_KEY`. Document conversion uses Pandoc; the API Docker image installs
it, and local API development on macOS needs `brew install pandoc`.
PDF conversion also needs WeasyPrint's Pango library; install it on macOS with
`brew install pango`.

In Chat, request a generated image, chart, short video, or a PDF, DOCX, or PPTX
document. Generated images and videos preview inline; downloadable documents
and other supported artifacts appear as cards.

To generate a music clip, set `REPLICATE_API_TOKEN` in `apps/api/.env`, then
ask Creative to create a beat or soundtrack and specify a duration of up to
30 seconds. Generated MP3 files play inline in the artifact card.

## Voice authentication

The API uses Whisper for transcription and SpeechBrain ECAPA for speaker
embeddings. Install `ffmpeg` on the API host to accept browser audio formats
other than WAV. On macOS, run `brew install ffmpeg`; on Ubuntu/Debian, run
`sudo apt-get update && sudo apt-get install ffmpeg`; on Windows, run
`winget install Gyan.FFmpeg`. Restart the API after installing it.

Voice login needs an enrolled owner voice profile; voice chat requires an
authenticated session. The legacy `hey_jarvis_v0.1.onnx` classifier is not
included in this public source handoff because its upstream model is licensed
CC BY-NC-SA 4.0. The Sherpaw keyword-spotting candidate is experimental and
disabled until its exact wake phrase is validated. Do not assume wake-word
detection is production-ready; use Chat's push-to-talk control unless you have
an approved, verified wake model. The Sherpaw runtime pack and its license are
in `apps/web/public/models/`. ONNX Runtime WASM binaries are copied into
`apps/web/public/onnxruntime/` before development and production builds.

The voice assistant uses authenticated PCM16 WebSocket streaming, Silero
VAD/ONNX for utterance boundaries, OpenAI Whisper (`OPENAI_API_KEY`) for
transcription, the existing LangGraph and approval workflow for the command,
and OpenAI `tts-1-hd` for spoken replies. To turn the assistant off, use the
same toggle; the browser stops any active voice stream.

Realtime voice connects from the API host to
`wss://api.openai.com/v1/realtime?model=gpt-realtime-2.1`. If the UI reports a
hostname resolution error, check that the API host can resolve and reach
`api.openai.com`; browser connectivity alone is not sufficient. For a trusted
OpenAI Realtime-compatible gateway, set `OPENAI_REALTIME_URL` to its secure
WebSocket URL in `apps/api/.env`, then restart the API. Keep `OPENAI_API_KEY`
configured for the provider.

## Phase 18: Graduated actions and integrations

The action policy assigns every registered tool a LOW, MEDIUM, or HIGH risk.
Low-risk reads run directly. Medium- and high-risk proposals are saved in the
existing `approvals` table, create a dashboard notification, and pause the
LangGraph run until an Owner/Admin decides. The chat stream emits an
`approval_required` SSE event as well as the normal graph update. A LinkedIn
post is stored as draft text in its pending approval; no post, message, SMS,
or call is sent before approval.

To test draft creation locally, keep `MOCK_MODE=true`, start the app, sign in
as an Owner, and send this in Chat:

```text
Post on LinkedIn: text: Announcing our new product launch.
```

Confirm that the Approvals page shows a pending `create_linkedin_post` action
with the proposed text and that the dashboard receives an approval
notification. Approving while mock mode is enabled exercises the full graph
without contacting LinkedIn. To enable the MCP integration, configure
`LINKEDIN_MCP_COMMAND`, `LINKEDIN_MCP_ARGS` (a JSON string array), and
`LINKEDIN_MCP_ACCESS_TOKEN` for a separately installed `linkedin-mcp-full` or
`octopus-linkedin` stdio server. Use that server's documented command and
arguments; the MCP child process receives only `HOME`, `PATH`, and the
LinkedIn access token.

Twilio requires `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, and
`TWILIO_PHONE_NUMBER`. Bind inbound callbacks to an existing Owner/Admin with
`TWILIO_TENANT_ID` and `TWILIO_USER_ID`, and configure `TWILIO_WEBHOOK_URL` to
the exact public `/api/v1/webhooks/twilio` URL for signature verification.
Calls additionally need a status callback URL if desired. Inbound SMS and
speech-gathered calls are routed to Digital Life; outbound SMS and calls
remain approval-gated.

Plaid configuration uses `PLAID_CLIENT_ID`, `PLAID_SECRET`, `PLAID_ENV`, and
a tokenized `PLAID_ACCESS_TOKEN` created by a Plaid Link flow. Phase 18 does
not add a bank-link UI or persist access tokens; inject the Plaid token from a
deployment secret store rather than storing bank login credentials. Bind the
monitor with `FINANCE_TENANT_ID` and `FINANCE_USER_ID`. The monitor checks
Plaid transaction deltas and matching Gmail bank alerts hourly and creates a
tenant notification for INR transactions at or above
`FINANCE_ALERT_THRESHOLD_INR` (default ₹1,00,000). Live Plaid calls outside
Sandbox also require `ALLOW_LIVE_FINANCE=true`.

Validate the integrations and governance path with:

```sh
(cd apps/api && uv run ruff check . && uv run pytest tests/test_phase18_integrations.py)
(cd apps/web && corepack pnpm tsc --noEmit)
```
