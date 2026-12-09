from uuid import UUID

from pydantic import Field

from src.core.rbac import UserRole
from src.schemas.common import Schema


class InviteUserRequest(Schema):
    email: str = Field(
        min_length=5,
        max_length=320,
        pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$",
    )
    role: UserRole
    tenant_id: UUID


class UpdateTenantUserRoleRequest(Schema):
    role: UserRole


class CreateTenantRequest(Schema):
    name: str = Field(min_length=2, max_length=200)
    domain: str | None = Field(default=None, min_length=3, max_length=253)


class InvitedUserCredentials(Schema):
    user_id: UUID
    email: str
    role: UserRole
    tenant_id: UUID
    temporary_password: str | None


class TenantSummary(Schema):
    id: UUID
    name: str
    domain: str | None = None
    role: UserRole


class UserSummary(Schema):
    id: UUID
    email: str | None
    full_name: str
    role: UserRole
    is_active: bool
    tenants: list[TenantSummary]


class CurrentUserRead(Schema):
    id: UUID
    email: str | None
    username: str | None = None
    full_name: str
    role: UserRole
    active_tenant_id: UUID
    tenants: list[TenantSummary]
