# Investing Power API Contracts

Status: **No Investing Power API has been implemented.**

The existing application API remains unchanged. No `/api/v1/investing/`
endpoints, OpenAPI schemas, investment authentication rules, market-data
responses, or investment audit events were added.

The deterministic calculation functions under
`apps/api/src/investing/domain/calculations.py` are internal Python functions,
not HTTP endpoints. They do not retrieve data, persist records, authorize
users, or produce investment advice.

Proposed future contracts must not be treated as available until separately
implemented and tested. Real-money order or broker endpoints are outside this
phase and remain unauthorized.
