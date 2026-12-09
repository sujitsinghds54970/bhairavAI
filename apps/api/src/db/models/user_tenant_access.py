from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import Enum, ForeignKey, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.core.rbac import UserRole
from src.db.base import Base, TimestampMixin

if TYPE_CHECKING:
    from src.db.models.tenant import Tenant
    from src.db.models.user import User


USER_ROLE_TYPE = Enum(
    UserRole,
    name="user_role",
    values_callable=lambda enum: [item.value for item in enum],
)


class UserTenantAccess(TimestampMixin, Base):
    __tablename__ = "user_tenant_access"
    __table_args__ = (
        UniqueConstraint("user_id", "tenant_id", name="uq_user_tenant_access_user_tenant"),
    )

    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    tenant_id: Mapped[UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    role: Mapped[UserRole] = mapped_column(USER_ROLE_TYPE, nullable=False)

    user: Mapped["User"] = relationship(back_populates="tenant_access")
    tenant: Mapped["Tenant"] = relationship(back_populates="user_access")
