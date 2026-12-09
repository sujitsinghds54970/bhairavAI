from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.db.models.shared_conversation import SharedConversation
from src.schemas.branding import (
    SharedConversationCreate,
    SharedConversationRead,
    SharedMessage,
)


class SharedConversationService:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self.session_factory = session_factory

    async def create(self, body: SharedConversationCreate) -> UUID:
        async with self.session_factory() as session, session.begin():
            conversation = SharedConversation(
                messages=[message.model_dump() for message in body.messages],
            )
            session.add(conversation)
            await session.flush()
            return conversation.id

    async def get(self, conversation_id: UUID) -> SharedConversationRead | None:
        async with self.session_factory() as session:
            conversation = await session.get(SharedConversation, conversation_id)
            if conversation is None:
                return None
            return SharedConversationRead(
                id=str(conversation.id),
                messages=[
                    SharedMessage.model_validate(message)
                    for message in conversation.messages
                ],
                created_at=conversation.created_at,
            )
