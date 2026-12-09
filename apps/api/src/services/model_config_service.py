from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.agents.models import ModelRouter
from src.core.config import Settings
from src.core.tenant_context import current_tenant_id
from src.db.models.model_config import ModelConfig
from src.schemas.model_config import (
    AvailableChatModel,
    OwnerModelConfigRead,
    OwnerModelConfigUpdate,
)


def _read_model_config(
    record: ModelConfig | None,
    router: ModelRouter,
) -> OwnerModelConfigRead:
    return OwnerModelConfigRead(
        public_model=record.public_model if record else None,
        owner_model=record.owner_model if record else None,
        use_public_default=record.use_public_default if record else False,
        use_owner_default=record.use_owner_default if record else False,
        model_source=record.model_source if record else "CLOUD",
        enable_pii_masking=record.enable_pii_masking if record else True,
        available_models=[
            AvailableChatModel(**model)
            for model in router.available_models()
        ],
    )


class ModelConfigService:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        settings: Settings,
    ) -> None:
        self.session_factory = session_factory
        self.router = ModelRouter(settings)

    async def get(self, tenant_id: UUID) -> OwnerModelConfigRead:
        async with self.session_factory() as session:
            record = await session.scalar(
                select(ModelConfig).where(ModelConfig.tenant_id == tenant_id)
            )
        return _read_model_config(record, self.router)

    async def update(
        self,
        tenant_id: UUID,
        values: OwnerModelConfigUpdate,
    ) -> OwnerModelConfigRead:
        available = {
            model["id"]: model
            for model in self.router.available_models()
        }
        public_available = {
            model_id
            for model_id, model in available.items()
            if model["provider"] in {"google", "groq"}
        }
        if values.public_model is not None and values.public_model not in public_available:
            raise ValueError("Public chat supports only configured Google and Groq models.")
        if values.owner_model is not None and values.owner_model not in available:
            raise ValueError("The selected owner chat model is not configured.")
        if values.use_public_default and values.public_model is None:
            raise ValueError("Select a public chat model before enabling its default.")
        if values.use_owner_default and values.owner_model is None:
            raise ValueError("Select an owner chat model before enabling its default.")

        async with self.session_factory() as session, session.begin():
            record = await session.scalar(
                select(ModelConfig).where(ModelConfig.tenant_id == tenant_id)
            )
            if record is None:
                record = ModelConfig(id=uuid4(), tenant_id=tenant_id)
                session.add(record)
            record.public_model = values.public_model
            record.owner_model = values.owner_model
            record.use_public_default = values.use_public_default
            record.use_owner_default = values.use_owner_default
            record.model_source = values.model_source.value
            record.enable_pii_masking = values.enable_pii_masking
            await session.flush()
            result = _read_model_config(record, self.router)
        return result


async def preferred_model_for_chat(
    session_factory: async_sessionmaker[AsyncSession],
    tenant_id: UUID,
    role: str,
) -> str | None:
    context_token = current_tenant_id.set(tenant_id)
    try:
        async with session_factory() as session:
            record = await session.scalar(
                select(ModelConfig).where(ModelConfig.tenant_id == tenant_id)
            )
    finally:
        current_tenant_id.reset(context_token)
    if record is None:
        return None
    if record.model_source == "LOCAL":
        return "local:bhairav-local"
    if role in {"PUBLIC", "MEMBER"} and record.use_public_default:
        return record.public_model
    if role == "OWNER" and record.use_owner_default:
        return record.owner_model
    return None


async def preferred_pii_masking_for_chat(
    session_factory: async_sessionmaker[AsyncSession],
    tenant_id: UUID,
    default_enabled: bool,
) -> bool:
    context_token = current_tenant_id.set(tenant_id)
    try:
        async with session_factory() as session:
            record = await session.scalar(
                select(ModelConfig).where(ModelConfig.tenant_id == tenant_id)
            )
    finally:
        current_tenant_id.reset(context_token)
    if record is None:
        return default_enabled
    return record.enable_pii_masking
