from typing import Any
from uuid import uuid4

import pytest
from openai import APIError

from src.api.v1.routes.chat import _build_memory_context
from src.memory.memory_service import MemoryService


class MockEmbeddingAPIError(APIError):
    def __init__(self) -> None:
        Exception.__init__(self, "Embedding service unavailable")


class FailingMemoryService(MemoryService):
    def __init__(self) -> None:
        pass

    async def search_memory(
        self,
        query: str,
        business_id: str | None,
        *,
        tenant_id: Any,
        limit: int = 5,
        include_tenant_memory: bool = False,
    ) -> list[dict[str, Any]]:
        raise MockEmbeddingAPIError


@pytest.mark.asyncio
async def test_chat_memory_provider_error_falls_back_to_empty_context() -> None:
    context = await _build_memory_context(
        FailingMemoryService(),
        "Hello Bhairav",
        None,
        uuid4(),
    )

    assert context == ""
