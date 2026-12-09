# ADR 003: Require human approval for consequential actions

- **Status:** Accepted
- **Decision date:** 2026-10-31

## Context

Agents may recommend or initiate actions with external or consequential
effects. Fully autonomous execution can surprise users and make errors costly.
Approval must be an enforceable workflow boundary rather than a prompt-only
instruction.

## Decision

Consequential actions pause at an explicit human-in-the-loop approval
checkpoint. The system records the proposed action, relevant context, requester,
decision, approver, and timestamps. Only an authorized approval resumes
execution; rejection or expiry terminates or safely redirects the workflow.

## Consequences

- Workflows must persist and resume approval state reliably.
- Authorization is checked when approval is submitted, not inferred from the
  agent's request.
- Approval UX and API behavior need clear pending, approved, rejected, and
  expired states.
- Low-risk actions may be exempt only through explicit, testable policy.
