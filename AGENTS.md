# Bhairav-AI Project Rules

## Project purpose

Bhairav-AI is a human-governed AI assistant platform. It combines a supervisor
agent, specialist agents, tool integrations, and durable memory. Actions with
external or consequential effects require explicit approval.

## Architecture and import rules

The application is organized into four layers, in this dependency order:

**Controllers → Services → Agents → Infrastructure**

- Controllers adapt HTTP, CLI, or other transport input into application calls.
- Services own application workflows, validation, and orchestration.
- Agents implement LLM-backed reasoning and delegate to approved capabilities.
- Infrastructure contains database, cache, model-provider, observability, and
  external-tool adapters.
- Imports and dependencies must flow only in the order shown. Never import
  backwards: infrastructure must not depend on agents, services, or controllers;
  agents must not depend on services or controllers; services must not depend on
  controllers.
- Shared contracts and domain types should live in a neutral domain/contracts
  module rather than creating a reverse dependency.
- Keep provider-specific and framework-specific code at the edge of the
  architecture. Do not put business rules in controllers or infrastructure.
- Human approval is a required boundary for consequential external actions.

## Repository layout

- `apps/api/`: Python API and agent application.
- `apps/web/`: Node-based web client.
- `infra/`: local container orchestration and database initialization.
- `docs/`: architecture and architecture decision records.

Keep changes scoped to the owning application or layer. Add or update tests and
documentation alongside behavior changes.

## Technology and commands

- Python dependencies and workspace management: `uv`.
- JavaScript dependencies and scripts: `pnpm`.
- Local infrastructure: Docker Compose using `infra/docker-compose.yml`.
- Root command shortcuts are defined in the `Makefile`; run `make help` to list
  them.

Typical setup is `cp .env.example .env`, `make install`, then `make dev`.
Never commit `.env`, credentials, generated files, or local data.

## Engineering rules

- Use typed Python and TypeScript; validate untrusted input at the boundary.
- Keep secrets in environment configuration and never log secrets or raw
  credentials.
- Make external side effects explicit, bounded, and approval-aware.
- Handle errors visibly; do not silently substitute success-shaped defaults.
- Prefer small, testable modules and existing project conventions.

## Definition of done

A change is done when:

1. It meets the requested behavior without unrelated changes.
2. Tests cover new behavior and relevant existing behavior remains intact.
3. `make lint`, `make typecheck`, and `make test` pass, or any unavailable
   prerequisite is clearly reported.
4. Configuration and documentation are updated when affected.
5. No secrets, generated artifacts, or unintended files are included.
