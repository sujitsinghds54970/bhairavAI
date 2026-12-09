# Architecture

## System overview

Bhairav-AI is a human-governed assistant platform. A request enters through an
API controller, is validated and coordinated by a service, and is routed to a
LangGraph supervisor. The supervisor selects a specialist agent or requests
clarification. Agents use explicit infrastructure adapters for model access,
memory, telemetry, and approved tools.

The dependency direction is:

**Controllers → Services → Agents → Infrastructure**

Imports flow only in this direction. Infrastructure code does not import
application layers, and agents do not import services or controllers. Shared
contracts and domain concepts belong in neutral modules.

## Main components

- **API and controllers:** transport handling, authentication boundary, request
  and response schemas, and streaming where needed.
- **Services:** application use cases, authorization checks, workflow
  coordination, and approval lifecycle.
- **Agent runtime:** LangGraph supervisor and specialist agents with bounded
  responsibilities and explicit tool access.
- **Infrastructure:** PostgreSQL with pgvector and `pg_trgm`, Redis, model
  provider adapters, MCP/tool adapters, and Langfuse observability.
- **Web client:** user-facing interaction, approval review, and conversation
  history.

## Request and approval flow

1. The controller validates the incoming request and passes a typed command to
   a service.
2. The service applies application-level policy and invokes the supervisor.
3. The supervisor routes to an appropriate specialist; agents may retrieve
   memory or request an allowed tool through an infrastructure port.
4. Before a consequential external action, the workflow creates a pending
   approval and pauses. The action is not executed until an authorized user
   approves it.
5. The service resumes the workflow with the approval decision and returns the
   resulting response through the controller.

Read-only and low-risk actions can follow policy-defined paths without an
approval pause. The policy must be explicit, auditable, and tested.

## Memory and persistence

PostgreSQL is the source of truth for durable application records, relational
metadata, and vector embeddings. `pgvector` enables semantic similarity search;
`pg_trgm` supports fuzzy text matching. Hybrid retrieval combines those signals
with metadata filters and recency rather than treating a vector match as the
only relevance signal. Redis is used for ephemeral cache and coordination
needs, not as the durable record of approvals or conversations.

The global `brand_settings` record is the source of truth for public and
owner-facing identity, theme colors, and promotion content. Owners manage it
through an authorized API; public clients can read the settings needed to
render the landing page. Chat graph state carries the configured identity into
agent prompts. Public conversation sharing is opt-in and creates a read-only
transcript snapshot addressed by an unguessable ID.

Authenticated and anonymous chat responses use server-sent events for token
streaming, with proxy buffering disabled on the API route. Owner model defaults
are stored per tenant and applied only to new chat requests; automatic model
routing remains available when a default is disabled. Editing a user message
truncates the later graph messages and regenerates the response, but is rejected
while the conversation is paused for human approval.

## Tenant isolation and authorization

Tenant memberships carry a tenant-specific role (`OWNER`, `ADMIN`, `MANAGER`,
`MEMBER`, or `VIEWER`). The API validates the selected tenant against the
authenticated user's memberships and resolves the matching `AgentScope` before
chat execution. Tool definitions also declare allowed roles; unauthorized
actions are rejected before reaching the approval interrupt.

Tenant-owned records carry a `tenant_id` and are protected by PostgreSQL
row-level security. The SQLAlchemy session sets `app.current_tenant`
transaction-locally and switches to the non-login `bhairav_app` database role,
which does not bypass RLS. Authentication-only lookups use a separate
restricted database role because user rows are also tenant-protected.

ERP OAuth client credentials, access tokens, and optional refresh tokens are
encrypted under tenant-specific Redis keys. Access-token Redis TTLs expire
60 seconds before the ERP-reported expiry; requests refresh using a stored
refresh token or reacquire via `client_credentials`. ERP requests use only the
current tenant's token and pass requested branch IDs to the ERP API for scope
validation; Bhairav does not fall back to a global service-account credential.
ERP branch, staff, and doctor writes are OWNER/ADMIN-only and pause at the
existing human-approval gate before sending an HTTP request.

The `DEPLOYMENT_MODE` setting selects `personal` or `saas`. SaaS signups receive
a private tenant, SaaS administrators are email-allowlisted and cannot access
tenant APIs, and integration tools are disabled for the public deployment.
Monthly model token usage is stored per user and tenant.

## Local development and deployment

`infra/docker-compose.yml` defines the API, web client, PostgreSQL, and Redis
services. PostgreSQL initialization enables the required extensions. API and
web build contexts refer to `apps/api` and `apps/web`, which are populated in
subsequent implementation phases. Environment-specific values belong in an
untracked `.env` file.

## Cross-cutting concerns

- Keep secrets out of source, logs, and persisted conversation content.
- Record approval decisions and consequential tool outcomes for auditability.
- Apply authentication, authorization, input validation, and rate limits at
  the appropriate boundaries.
- Instrument model and workflow behavior through Langfuse when configured.
- Make provider failures and tool failures visible; do not report an
  unexecuted action as successful.
