from contextvars import ContextVar
from uuid import UUID

current_tenant_id: ContextVar[UUID | None] = ContextVar(
    "current_tenant_id",
    default=None,
)


def set_current_tenant(tenant_id: UUID | None) -> None:
    current_tenant_id.set(tenant_id)
