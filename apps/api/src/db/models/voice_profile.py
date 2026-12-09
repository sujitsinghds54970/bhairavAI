from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import ForeignKey, LargeBinary, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.db.base import Base, TimestampMixin

if TYPE_CHECKING:
    from src.db.models.user import User


class VoiceProfile(TimestampMixin, Base):
    __tablename__ = "voice_profiles"
    __table_args__ = (UniqueConstraint("user_id", name="uq_voice_profiles_user_id"),)

    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    encrypted_embedding: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    passphrase_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    encoder_name: Mapped[str] = mapped_column(String(160), nullable=False)

    user: Mapped["User"] = relationship()
