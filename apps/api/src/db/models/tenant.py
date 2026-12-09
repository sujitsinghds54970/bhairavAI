from typing import TYPE_CHECKING

from sqlalchemy import Index, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.db.base import Base, TimestampMixin

if TYPE_CHECKING:
    from src.db.models.user_tenant_access import UserTenantAccess


class Tenant(TimestampMixin, Base):
    __tablename__ = "tenants"
    __table_args__ = (Index("ix_tenants_domain", "domain", unique=True),)

    name: Mapped[str] = mapped_column(String(200), nullable=False)
    slug: Mapped[str] = mapped_column(String(200), unique=True, index=True, nullable=False)
    domain: Mapped[str | None] = mapped_column(String(253), nullable=True)

    user_access: Mapped[list["UserTenantAccess"]] = relationship(
        back_populates="tenant",
        passive_deletes="all",
    )
