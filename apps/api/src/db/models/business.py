from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.db.base import Base, TimestampMixin

if TYPE_CHECKING:
    from src.db.models.conversation import Conversation
    from src.db.models.tenant import Tenant
    from src.db.models.user import User


class Business(TimestampMixin, Base):
    __tablename__ = "businesses"

    owner_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    tenant_id: Mapped[UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    slug: Mapped[str] = mapped_column(String(200), unique=True, index=True, nullable=False)

    owner: Mapped["User"] = relationship(back_populates="businesses")
    conversations: Mapped[list["Conversation"]] = relationship(back_populates="business")
    tenant: Mapped["Tenant"] = relationship()
