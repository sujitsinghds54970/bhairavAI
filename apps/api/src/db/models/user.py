from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import Boolean, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.core.rbac import UserRole
from src.db.base import Base, TimestampMixin
from src.db.models.user_tenant_access import USER_ROLE_TYPE

if TYPE_CHECKING:
    from src.db.models.business import Business
    from src.db.models.conversation import Conversation
    from src.db.models.user_tenant_access import UserTenantAccess


class User(TimestampMixin, Base):
    __tablename__ = "users"
    __table_args__ = (
        UniqueConstraint("phone_number", name="uq_users_phone_number"),
    )

    email: Mapped[str | None] = mapped_column(String(320), unique=True, index=True)
    username: Mapped[str | None] = mapped_column(String(32), unique=True, nullable=True)
    phone_number: Mapped[str | None] = mapped_column(String(16))
    full_name: Mapped[str] = mapped_column(String(200), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    tenant_id: Mapped[UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_superuser: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    role: Mapped[UserRole] = mapped_column(
        USER_ROLE_TYPE,
        default=UserRole.MEMBER,
        nullable=False,
    )

    businesses: Mapped[list["Business"]] = relationship(back_populates="owner")
    conversations: Mapped[list["Conversation"]] = relationship(back_populates="user")
    tenant_access: Mapped[list["UserTenantAccess"]] = relationship(back_populates="user")
