from uuid import UUID, uuid4

import pytest
from langchain_core.messages import AIMessage
from sqlalchemy import delete, select

from src.core.config import get_settings
from src.core.tenant_context import current_tenant_id
from src.db.models.conversation import Conversation
from src.db.models.document_chunk import DocumentChunk
from src.db.models.execution_trace import ExecutionTrace
from src.db.models.tenant import Tenant
from src.db.models.user_tenant_access import UserTenantAccess
from src.db.session import create_database_engine, create_session_factory
from src.memory.memory_service import MemoryService, mock_embedding
from src.services.chat_service import stream_chat


@pytest.mark.asyncio
async def test_add_and_search_memory_uses_mock_embeddings() -> None:
    settings = get_settings()
    engine = create_database_engine(settings.database_url)
    session_factory = create_session_factory(engine)
    async with session_factory() as session:
        tenant_id = await session.scalar(
            select(Tenant.id).where(Tenant.slug == "default-company")
        )
    assert tenant_id is not None
    context_token = current_tenant_id.set(tenant_id)
    service = MemoryService(
        session_factory,
        settings.model_copy(update={"mock_mode": True, "openai_api_key": ""}),
    )
    business_id = str(uuid4())
    other_business_id = str(uuid4())
    matching_text = "The annual revenue grew after the company expanded its retail locations."
    unrelated_text = "The blue ceramic vase was placed beside a quiet mountain lake."

    try:
        matching_id = await service.add_memory(
            matching_text,
            business_id,
            {"source": "test", "kind": "business_rule"},
            tenant_id=tenant_id,
        )
        await service.add_memory(
            unrelated_text,
            business_id,
            {"source": "test"},
            tenant_id=tenant_id,
        )
        await service.add_memory(
            "Revenue planning belongs to a different organization.",
            other_business_id,
            {"source": "test"},
            tenant_id=tenant_id,
        )

        results = await service.search_memory(
            "annual revenue growth",
            business_id,
            tenant_id=tenant_id,
            limit=2,
        )

        assert len(results) == 2
        assert results[0]["id"] == matching_id
        assert results[0]["content"] == matching_text
        assert results[0]["metadata"]["kind"] == "business_rule"
        assert all(result["business_id"] == business_id for result in results)
    finally:
        async with session_factory() as session:
            await session.execute(
                delete(DocumentChunk).where(
                    DocumentChunk.business_id.in_([business_id, other_business_id]),
                    DocumentChunk.tenant_id == tenant_id,
                )
            )
            await session.commit()
        await engine.dispose()
        current_tenant_id.reset(context_token)


@pytest.mark.asyncio
async def test_episode_summary_stores_tenant_and_participant_metadata() -> None:
    settings = get_settings()
    engine = create_database_engine(settings.database_url)
    session_factory = create_session_factory(engine)
    async with session_factory() as session:
        tenant_id = await session.scalar(
            select(Tenant.id).where(Tenant.slug == "default-company")
        )
    assert tenant_id is not None
    context_token = current_tenant_id.set(tenant_id)
    business_id = str(uuid4())
    participant_id = uuid4()
    conversation_id = uuid4()
    stored_ids: list[UUID] = []
    try:
        service = MemoryService(
            session_factory,
            settings.model_copy(update={"mock_mode": True, "openai_api_key": ""}),
        )
        memory_id = await service.summarize_and_store_episode(
            task="The user approved the annual Northstar renewal for next November.",
            outcome="The renewal was recorded with the agreed amount and date.",
            business_id=business_id,
            tenant_id=tenant_id,
            participant_ids=[participant_id],
            conversation_id=conversation_id,
        )
        if memory_id is not None:
            stored_ids.append(memory_id)
        tenant_memory_id = await service.summarize_and_store_episode(
            task="The user prefers weekly executive summaries for ongoing work.",
            outcome="Weekly summaries will be provided for future status updates.",
            business_id=None,
            tenant_id=tenant_id,
            participant_ids=[participant_id],
            conversation_id=conversation_id,
        )
        if tenant_memory_id is not None:
            stored_ids.append(tenant_memory_id)

        assert memory_id is not None
        assert tenant_memory_id is not None
        results = await service.search_memory(
            "Northstar renewal next November",
            business_id,
            tenant_id=tenant_id,
        )
        assert results[0]["id"] == memory_id
        metadata = results[0]["metadata"]
        assert metadata["kind"] == "episodic_memory"
        assert metadata["tenant_id"] == str(tenant_id)
        assert metadata["participants"] == [str(participant_id)]
        assert metadata["conversation_id"] == str(conversation_id)
        assert metadata["timestamp"]
        tenant_results = await service.search_memory(
            "weekly executive summaries",
            None,
            tenant_id=tenant_id,
        )
        assert tenant_results[0]["id"] == tenant_memory_id
        business_and_tenant_results = await service.search_memory(
            "weekly executive summaries",
            business_id,
            tenant_id=tenant_id,
            include_tenant_memory=True,
        )
        assert tenant_memory_id in [result["id"] for result in business_and_tenant_results]
    finally:
        async with session_factory() as session:
            if stored_ids:
                await session.execute(
                    delete(DocumentChunk).where(
                        DocumentChunk.id.in_(stored_ids),
                        DocumentChunk.tenant_id == tenant_id,
                    )
                )
            await session.commit()
        await engine.dispose()
        current_tenant_id.reset(context_token)


def test_mock_embedding_is_deterministic_and_normalized() -> None:
    first = mock_embedding("Business remembers annual revenue")
    second = mock_embedding("Business remembers annual revenue")

    assert first == second
    assert len(first) == 1536
    assert sum(value * value for value in first) == pytest.approx(1.0)


@pytest.mark.asyncio
async def test_chat_injects_and_persists_business_memory(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = get_settings()
    monkeypatch.setattr(
        "src.services.chat_service.MemoryService",
        lambda memory_session_factory, _settings=None: MemoryService(
            memory_session_factory,
            settings.model_copy(update={"mock_mode": True, "openai_api_key": ""}),
        ),
    )
    engine = create_database_engine(settings.database_url)
    session_factory = create_session_factory(engine)
    business_id = uuid4()
    conversation_id = uuid4()
    async with session_factory() as session:
        tenant_id = await session.scalar(
            select(Tenant.id).where(Tenant.slug == "default-company")
        )
        user_id = await session.scalar(
            select(UserTenantAccess.user_id)
            .where(UserTenantAccess.role == "OWNER")
            .limit(1)
        )
    assert tenant_id is not None
    assert user_id is not None
    context_token = current_tenant_id.set(tenant_id)
    async with session_factory() as session:
        session.add(
            Conversation(
                id=conversation_id,
                user_id=user_id,
                tenant_id=tenant_id,
                title="Trace test conversation",
            )
        )
        await session.commit()
    answer = "Bhairav memory says the Northstar renewal is scheduled for November."
    memory_context = "Northstar renewal is scheduled for November."

    class StubGraph:
        async def astream(self, graph_input, *, config, stream_mode):
            assert graph_input["memory_context"] == memory_context
            yield {"personal_assistant": {"messages": [AIMessage(content=answer)]}}

    try:
        events = [
            event
            async for event in stream_chat(
                StubGraph(),
                session_factory=session_factory,
                conversation_id=conversation_id,
                user_id=user_id,
                business_id=business_id,
                tenant_id=tenant_id,
                user_role="OWNER",
                allowed_agents=["personal_assistant", "verification_agent"],
                allowed_tools=["web_search", "send_email"],
                graph_thread_id=str(uuid4()),
                task="When is the Northstar renewal?",
                memory_context=memory_context,
            )
        ]
        assert any("event: conversation" in event for event in events)

        results = await MemoryService(
            session_factory,
            settings.model_copy(update={"mock_mode": True, "openai_api_key": ""}),
        ).search_memory(
            "Northstar renewal November",
            str(business_id),
            tenant_id=tenant_id,
        )
        assert results
        assert results[0]["metadata"]["kind"] == "conversation_turn"
        assert results[0]["metadata"]["conversation_id"] == str(conversation_id)
        assert answer in results[0]["content"]
    finally:
        async with session_factory() as session:
            await session.execute(
                delete(DocumentChunk).where(
                    DocumentChunk.business_id == str(business_id),
                    DocumentChunk.tenant_id == tenant_id,
                )
            )
            await session.execute(
                delete(ExecutionTrace).where(
                    ExecutionTrace.conversation_id == conversation_id,
                    ExecutionTrace.tenant_id == tenant_id,
                )
            )
            await session.execute(
                delete(Conversation).where(Conversation.id == conversation_id)
            )
            await session.commit()
        await engine.dispose()
        current_tenant_id.reset(context_token)
