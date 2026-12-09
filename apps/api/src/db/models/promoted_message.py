from sqlalchemy import Boolean, String
from sqlalchemy.orm import Mapped, mapped_column

from src.db.base import Base, TimestampMixin


class PromotedMessage(TimestampMixin, Base):
    __tablename__ = "promoted_messages"

    content: Mapped[str] = mapped_column(String(500), nullable=False)
    target_url: Mapped[str | None] = mapped_column(String(2_000))
    is_active: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
