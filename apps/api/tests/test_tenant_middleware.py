from uuid import uuid4

import pytest
from starlette.types import Message, Receive, Scope, Send

from src.core.middleware import TenantContextMiddleware
from src.core.tenant_context import current_tenant_id


@pytest.mark.asyncio
async def test_tenant_middleware_does_not_trust_client_tenant_header() -> None:
    existing_tenant = uuid4()
    context_token = current_tenant_id.set(existing_tenant)

    async def app(_scope: Scope, _receive: Receive, _send: Send) -> None:
        assert current_tenant_id.get() is None

    async def receive() -> Message:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(_message: Message) -> None:
        return None

    scope: Scope = {
        "type": "http",
        "headers": [(b"x-tenant-id", str(uuid4()).encode("ascii"))],
    }

    try:
        await TenantContextMiddleware(app)(scope, receive, send)
        assert current_tenant_id.get() == existing_tenant
    finally:
        current_tenant_id.reset(context_token)
