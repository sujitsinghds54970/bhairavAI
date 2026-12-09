from starlette.types import ASGIApp, Receive, Scope, Send

from src.core.tenant_context import current_tenant_id


class TenantContextMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in {"http", "websocket"}:
            await self.app(scope, receive, send)
            return

        context_token = current_tenant_id.set(None)
        try:
            await self.app(scope, receive, send)
        finally:
            current_tenant_id.reset(context_token)
