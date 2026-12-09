from uuid import UUID

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import StructuredTool
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.agents.specialists.specialist_agent import create_specialist_node
from src.agents.state import BhairavState
from src.core.config import Settings, get_settings
from src.core.logging import get_logger
from src.memory.memory_service import MemoryService

logger = get_logger(__name__)


class RagSearchInput(BaseModel):
    query: str = Field(min_length=1, max_length=1_000)


_SYSTEM_PROMPT = (
    "You are Bhairav's Expert Consultant Agent for healthcare, legal, architecture, "
    "and science. Use rag_search for relevant tenant-scoped indexed documents and "
    "web_search for current medical, legal, or scientific sources. Cite source URLs "
    "when supplied. Do not present yourself as a licensed professional or replace "
    "clinical or legal advice. Avoid requesting or exposing unnecessary personal "
    "health information; structure clinical drafts with privacy-conscious placeholders. "
    "Clearly distinguish sourced facts, general information, and recommendations."
)


def create_expert_agent(settings: Settings | None = None):
    active_settings = settings or get_settings()

    def create_rag_tools(
        state: BhairavState,
        config: RunnableConfig,
    ) -> list[StructuredTool]:
        async def rag_search(query: str) -> str:
            configurable = config.get("configurable", {})
            session_factory: async_sessionmaker[AsyncSession] | None = configurable.get(
                "session_factory"
            )
            tenant_id = state.get("tenant_id")
            if session_factory is None or not tenant_id:
                raise RuntimeError("Tenant-scoped memory search is unavailable.")
            try:
                memories = await MemoryService(
                    session_factory,
                    active_settings,
                ).search_memory(
                    query,
                    state.get("business_id") or None,
                    tenant_id=UUID(tenant_id),
                    limit=5,
                    include_tenant_memory=bool(state.get("business_id")),
                )
            except Exception as exc:
                logger.exception("expert_rag_search_failed", error_type=type(exc).__name__)
                raise RuntimeError(f"Indexed memory search failed: {type(exc).__name__}.") from exc
            return "\n\n".join(
                f"[{memory['metadata'].get('source', 'Memory')}]\n{memory['content']}"
                for memory in memories
            ) or "No relevant indexed memory was found."

        return [
            StructuredTool.from_function(
                coroutine=rag_search,
                name="rag_search",
                description=(
                    "Search tenant-scoped indexed memories and uploaded documents for "
                    "evidence relevant to the expert request."
                ),
                args_schema=RagSearchInput,
            )
        ]

    return create_specialist_node(
        "expert_agent",
        _SYSTEM_PROMPT,
        active_settings,
        extra_tools_factory=create_rag_tools,
    )
