from uuid import UUID

from sqlalchemy import Boolean, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from src.db.base import Base, TimestampMixin


class ModelConfig(TimestampMixin, Base):
    __tablename__ = "model_configs"
    __table_args__ = (
        UniqueConstraint("tenant_id", name="uq_model_configs_tenant_id"),
    )

    tenant_id: Mapped[UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"),
        nullable=False,
    )
    public_model: Mapped[str | None] = mapped_column(String(300))
    owner_model: Mapped[str | None] = mapped_column(String(300))
    use_public_default: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        nullable=False,
    )
    use_owner_default: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        nullable=False,
    )
    model_source: Mapped[str] = mapped_column(
        String(16),
        default="CLOUD",
        nullable=False,
    )
    enable_pii_masking: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        nullable=False,
    )
