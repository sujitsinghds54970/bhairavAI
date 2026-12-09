from typing import Any
from uuid import UUID

from langchain_text_splitters import RecursiveCharacterTextSplitter
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.core.config import Settings
from src.memory.memory_service import MemoryService


class RAGIngestionService:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        settings: Settings | None = None,
        *,
        chunk_size: int = 1000,
        chunk_overlap: int = 200,
    ) -> None:
        self.memory_service = MemoryService(session_factory, settings)
        self.text_splitter = RecursiveCharacterTextSplitter(
            chunk_size=chunk_size,
            chunk_overlap=chunk_overlap,
            add_start_index=True,
        )

    async def ingest_document(
        self,
        text: str,
        business_id: str,
        metadata: dict[str, Any],
        *,
        tenant_id: UUID,
    ) -> list[UUID]:
        if not text.strip():
            raise ValueError("Document text must not be empty")
        chunks = self.text_splitter.create_documents([text])
        if not chunks:
            raise ValueError("Document did not produce any memory chunks")

        memories: list[tuple[str, str, dict[str, Any]]] = []
        for index, chunk in enumerate(chunks):
            chunk_metadata = {
                **metadata,
                "chunk_index": index,
                "start_index": chunk.metadata.get("start_index", 0),
            }
            memories.append(
                (
                    chunk.page_content,
                    business_id,
                    chunk_metadata,
                )
            )
        return await self.memory_service.add_memories(memories, tenant_id=tenant_id)
