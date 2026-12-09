from sqlalchemy import Boolean, Float, String
from sqlalchemy.orm import Mapped, mapped_column

from src.db.base import Base, TimestampMixin


class BrandSettings(TimestampMixin, Base):
    __tablename__ = "brand_settings"

    agent_name: Mapped[str] = mapped_column(String(100), nullable=False)
    creator_name: Mapped[str] = mapped_column(String(200), nullable=False)
    agent_description: Mapped[str] = mapped_column(String(1_000), nullable=False)
    primary_color: Mapped[str] = mapped_column(String(7), nullable=False)
    background_color: Mapped[str] = mapped_column(String(7), nullable=False)
    accent_color: Mapped[str] = mapped_column(String(7), nullable=False)
    promo_content: Mapped[str | None] = mapped_column(String(500))
    promo_target_url: Mapped[str | None] = mapped_column(String(2_000))
    promo_video_url: Mapped[str | None] = mapped_column(String(2_000))
    promo_is_active: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    logo_url: Mapped[str | None] = mapped_column(String(2_000))
    favicon_url: Mapped[str | None] = mapped_column(String(2_000))
    allow_public_paid_models: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False
    )
    require_phone_otp: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    show_public_orb: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    allow_public_voice: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False
    )
    voice_presence_enabled: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False
    )
    voice_spoken_responses: Mapped[bool] = mapped_column(
        Boolean, default=True, nullable=False
    )
    voice_barge_in: Mapped[bool] = mapped_column(
        Boolean, default=True, nullable=False
    )
    voice_wake_sensitivity: Mapped[float] = mapped_column(
        Float, default=0.5, nullable=False
    )
