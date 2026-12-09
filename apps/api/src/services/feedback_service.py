from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.core.privacy import PrivacySanitizer
from src.core.tenant_context import current_tenant_id
from src.db.models.conversation import Conversation
from src.db.models.feedback import Feedback
from src.db.models.interaction_log import InteractionLog
from src.schemas.feedback import FeedbackCreate, FeedbackRead


class FeedbackService:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self.session_factory = session_factory

    async def record(
        self,
        *,
        tenant_id: UUID,
        user_id: UUID,
        values: FeedbackCreate,
    ) -> FeedbackRead:
        context_token = current_tenant_id.set(tenant_id)
        try:
            sanitizer = PrivacySanitizer(enabled=True)
            safe_prompt = sanitizer.sanitize_prompt(values.prompt)
            safe_response = sanitizer.sanitize_prompt(values.response)
            safe_edited_response = (
                sanitizer.sanitize_prompt(values.edited_response)
                if values.edited_response
                else None
            )
            async with self.session_factory() as session, session.begin():
                conversation = await session.scalar(
                    select(Conversation).where(
                        Conversation.id == values.conversation_id,
                        Conversation.user_id == user_id,
                        Conversation.tenant_id == tenant_id,
                    )
                )
                if conversation is None:
                    raise ValueError("Conversation was not found.")
                interaction = InteractionLog(
                    user_id=user_id,
                    tenant_id=tenant_id,
                    conversation_id=values.conversation_id,
                    prompt=safe_prompt,
                    response=safe_response,
                )
                session.add(interaction)
                await session.flush()
                feedback = Feedback(
                    user_id=user_id,
                    tenant_id=tenant_id,
                    interaction_id=interaction.id,
                    rating=values.rating,
                    edited_response=safe_edited_response,
                )
                session.add(feedback)
                await session.flush()
                await session.refresh(feedback)
                return FeedbackRead.model_validate(feedback)
        finally:
            current_tenant_id.reset(context_token)
