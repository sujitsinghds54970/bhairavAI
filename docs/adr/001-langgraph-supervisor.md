# ADR 001: Use a LangGraph supervisor for agent orchestration

- **Status:** Accepted
- **Decision date:** 2026-10-31

## Context

Bhairav-AI needs to route user requests among specialist agents while retaining
control over workflow state, tool permissions, retries, and pauses for human
input. Ad hoc model-driven delegation would make control flow and approval
boundaries difficult to inspect and test.

## Decision

Use a LangGraph supervisor graph as the orchestration mechanism. The supervisor
routes work to narrowly scoped specialist agents, and workflows use explicit
graph state and transitions. Tool access is provided through approved
infrastructure adapters rather than unrestricted agent capabilities.

## Consequences

- Routing and workflow transitions can be inspected and tested as graph
  behavior.
- Specialist responsibilities and tool permissions remain explicit.
- Graph state and checkpoint compatibility must be treated as application
  concerns when workflows evolve.
- The supervisor must not bypass service-level policy or human approval
  checkpoints.
