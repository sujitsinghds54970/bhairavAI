from collections.abc import Sequence
from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.runnables import Runnable
from langchain_core.tools import BaseTool
from langchain_openai import ChatOpenAI

from src.agents.models import ModelRouter
from src.core.config import Settings


def bind_agent_tools(
    model: BaseChatModel | None,
    tools: Sequence[BaseTool],
    settings: Settings,
    *,
    supports_vision: bool = False,
    role: str | None = None,
    preferred_model: str | None = None,
) -> Runnable[Any, Any]:
    def bind_tools_to_model(candidate: BaseChatModel) -> Runnable[Any, Any]:
        if isinstance(candidate, ChatOpenAI):
            return candidate.bind_tools(tools=tools, parallel_tool_calls=False)
        return candidate.bind_tools(tools=tools)

    if model is not None:
        return bind_tools_to_model(model)
    return ModelRouter(settings).get_llm_with_fallbacks(
        transform=bind_tools_to_model,
        supports_vision=supports_vision,
        role=role,
        preferred_model=preferred_model,
    )
