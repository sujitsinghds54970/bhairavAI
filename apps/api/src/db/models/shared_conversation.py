from typing import Any

from sqlalchemy import JSON
from sqlalchemy.orm import Mapped, mapped_column

from src.db.base import Base, TimestampMixin


class SharedConversation(TimestampMixin, Base):
    __tablename__ = "shared_conversations"

    messages: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False)
