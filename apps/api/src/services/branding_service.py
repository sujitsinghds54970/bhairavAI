from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.db.models.brand_settings import BrandSettings
from src.schemas.branding import (
    BrandingRead,
    OwnerBrandingUpdate,
    PromotionRead,
    PublicBrandingRead,
)

_BRAND_SETTINGS_ID = UUID("00000000-0000-0000-0000-000000000001")
_MISSING_SETTINGS = "Brand settings are not initialized. Apply the latest migration."


def _owner_read(record: BrandSettings, require_phone_otp_default: bool) -> BrandingRead:
    return BrandingRead(
        agent_name=record.agent_name,
        creator_name=record.creator_name,
        agent_description=record.agent_description,
        primary_color=record.primary_color,
        background_color=record.background_color,
        accent_color=record.accent_color,
        promo_content=record.promo_content,
        promo_target_url=record.promo_target_url,
        promo_video_url=record.promo_video_url,
        promo_is_active=record.promo_is_active,
        logo_url=record.logo_url,
        favicon_url=record.favicon_url,
        allow_public_paid_models=record.allow_public_paid_models,
        require_phone_otp=(
            record.require_phone_otp
            if record.require_phone_otp is not None
            else require_phone_otp_default
        ),
        show_public_orb=record.show_public_orb,
        allow_public_voice=record.allow_public_voice,
        voice_presence_enabled=record.voice_presence_enabled,
        voice_spoken_responses=record.voice_spoken_responses,
        voice_barge_in=record.voice_barge_in,
        voice_wake_sensitivity=record.voice_wake_sensitivity,
        updated_at=record.updated_at,
    )


class BrandingService:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self.session_factory = session_factory

    async def get_owner_settings(
        self,
        *,
        require_phone_otp_default: bool = False,
    ) -> BrandingRead:
        async with self.session_factory() as session:
            record = await session.get(BrandSettings, _BRAND_SETTINGS_ID)
            if record is None:
                raise RuntimeError(_MISSING_SETTINGS)
            return _owner_read(record, require_phone_otp_default)

    async def get_public_settings(
        self,
        *,
        require_phone_otp_default: bool = False,
    ) -> PublicBrandingRead:
        async with self.session_factory() as session:
            record = await session.get(BrandSettings, _BRAND_SETTINGS_ID)
            if record is None:
                raise RuntimeError(_MISSING_SETTINGS)
            return PublicBrandingRead(
                agent_name=record.agent_name,
                creator_name=record.creator_name,
                agent_description=record.agent_description,
                primary_color=record.primary_color,
                background_color=record.background_color,
                accent_color=record.accent_color,
                logo_url=record.logo_url,
                favicon_url=record.favicon_url,
                allow_public_paid_models=record.allow_public_paid_models,
                require_phone_otp=(
                    record.require_phone_otp
                    if record.require_phone_otp is not None
                    else require_phone_otp_default
                ),
                show_public_orb=record.show_public_orb,
                allow_public_voice=record.allow_public_voice,
            )

    async def get_active_promotion(self) -> PromotionRead | None:
        async with self.session_factory() as session:
            record = await session.get(BrandSettings, _BRAND_SETTINGS_ID)
            if record is None:
                raise RuntimeError(_MISSING_SETTINGS)
            if not record.promo_is_active or not (
                record.promo_content or record.promo_video_url
            ):
                return None
            return PromotionRead(
                content=record.promo_content or "",
                target_url=record.promo_target_url or "",
                video_url=record.promo_video_url,
            )

    async def update(self, values: OwnerBrandingUpdate) -> BrandingRead:
        async with self.session_factory() as session, session.begin():
            record = await session.get(BrandSettings, _BRAND_SETTINGS_ID)
            if record is None:
                raise RuntimeError(_MISSING_SETTINGS)
            record.agent_name = values.agent_name
            record.creator_name = values.creator_name
            record.agent_description = values.agent_description
            record.primary_color = values.primary_color
            record.background_color = values.background_color
            record.accent_color = values.accent_color
            record.promo_content = values.promo_content
            record.promo_target_url = (
                str(values.promo_target_url) if values.promo_target_url else None
            )
            record.promo_video_url = str(values.promo_video_url) if values.promo_video_url else None
            record.promo_is_active = values.promo_is_active
            record.logo_url = values.logo_url
            record.favicon_url = values.favicon_url
            record.allow_public_paid_models = values.allow_public_paid_models
            record.require_phone_otp = values.require_phone_otp
            record.show_public_orb = values.show_public_orb
            record.allow_public_voice = values.allow_public_voice
            record.voice_presence_enabled = values.voice_presence_enabled
            record.voice_spoken_responses = values.voice_spoken_responses
            record.voice_barge_in = values.voice_barge_in
            record.voice_wake_sensitivity = values.voice_wake_sensitivity
            await session.flush()
            await session.refresh(record)
            return _owner_read(record, values.require_phone_otp)

    async def update_promotion(
        self,
        *,
        content: str,
        target_url: str | None,
        video_url: str | None = None,
        is_active: bool,
    ) -> PromotionRead:
        async with self.session_factory() as session, session.begin():
            record = await session.get(BrandSettings, _BRAND_SETTINGS_ID)
            if record is None:
                raise RuntimeError(_MISSING_SETTINGS)
            record.promo_content = content
            record.promo_target_url = target_url
            record.promo_video_url = video_url
            record.promo_is_active = is_active
            await session.flush()
            return PromotionRead(
                content=record.promo_content or "",
                target_url=record.promo_target_url or "",
                video_url=record.promo_video_url,
            )

    async def set_phone_otp_required(self, required: bool) -> None:
        async with self.session_factory() as session, session.begin():
            record = await session.get(BrandSettings, _BRAND_SETTINGS_ID)
            if record is None:
                raise RuntimeError(_MISSING_SETTINGS)
            record.require_phone_otp = required
