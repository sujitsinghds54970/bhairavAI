from uuid import UUID

from sqlalchemy import JSON, ForeignKey, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from src.core.rbac import UserRole
from src.db.base import Base, TimestampMixin
from src.db.models.user_tenant_access import USER_ROLE_TYPE


class AgentScope(TimestampMixin, Base):
    __tablename__ = "agent_scopes"
    __table_args__ = (
        UniqueConstraint("tenant_id", "role", name="uq_agent_scopes_tenant_role"),
    )

    tenant_id: Mapped[UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    role: Mapped[UserRole] = mapped_column(
        USER_ROLE_TYPE,
        nullable=False,
    )
    allowed_agents: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    allowed_tools: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
