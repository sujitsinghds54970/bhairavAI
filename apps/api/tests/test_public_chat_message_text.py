import json
from collections.abc import AsyncIterator
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from fastapi import Request
from langchain_core.messages import AIMessage, AIMessageChunk

from src.api.v1.routes import public_chat
from src.api.v1.routes.public_chat import _message_text, _stream_public_chat
from src.schemas.chat import PublicChatRequest


def test_message_text_extracts_text_blocks_and_ignores_non_text_blocks() -> None:
    assert _message_text(
        [
            "A text chunk",
            {"type": "text", "text": "Answer"},
            {"type": "image_url", "image_url": {"url": "data:image/png;base64,..."}},
            {"type": "text", "text": "continued"},
        ]
    ) == "A text chunk\nAnswer\ncontinued"


def test_message_text_preserves_plain_text_and_ignores_non_text_content() -> None:
    assert _message_text("Plain answer") == "Plain answer"
    assert _message_text([{"type": "image_url", "url": "image"}]) == ""
    assert _message_text(None) == ""


@pytest.mark.asyncio
async def test_public_chat_emits_incremental_tokens_and_completion() -> None:
    class StreamingGraph:
        async def astream_events(
            self,
            *_args: Any,
            **_kwargs: Any,
        ) -> AsyncIterator[dict[str, Any]]:
            yield {
                "event": "on_chat_model_stream",
                "metadata": {"langgraph_node": "personal_assistant"},
                "data": {"chunk": AIMessageChunk(content="hello")},
            }
            yield {
                "event": "on_chain_end",
                "data": {"output": {"messages": []}},
            }

    events = [
        event
        async for event in _stream_public_chat(StreamingGraph(), {}, {})
    ]

    assert events[0] == 'event: token\ndata: {"text": "hello"}\n\n'
    assert events[1].startswith('event: complete\ndata: {"message": "hello"')


@pytest.mark.asyncio
async def test_public_chat_preserves_markdown_for_the_frontend_renderer() -> None:
    markdown = "## Summary\n\n**Key point**"

    class MarkdownGraph:
        async def astream_events(
            self,
            *_args: Any,
            **_kwargs: Any,
        ) -> AsyncIterator[dict[str, Any]]:
            yield {
                "event": "on_chat_model_stream",
                "metadata": {"langgraph_node": "personal_assistant"},
                "data": {"chunk": AIMessageChunk(content=markdown)},
            }
            yield {
                "event": "on_chain_end",
                "data": {"output": {"messages": []}},
            }

    events = [event async for event in _stream_public_chat(MarkdownGraph(), {}, {})]
    token = json.loads(events[0].split("data: ", maxsplit=1)[1])
    completion = json.loads(events[1].split("data: ", maxsplit=1)[1])

    assert token["text"] == markdown
    assert completion["message"] == markdown


@pytest.mark.asyncio
async def test_public_chat_sanitizes_identity_claims_split_across_chunks() -> None:
    class IdentityGraph:
        async def astream_events(
            self,
            *_args: Any,
            **_kwargs: Any,
        ) -> AsyncIterator[dict[str, Any]]:
            for text in ("I am Chat", "GPT, an AI language model."):
                yield {
                    "event": "on_chat_model_stream",
                    "metadata": {"langgraph_node": "personal_assistant"},
                    "data": {"chunk": AIMessageChunk(content=text)},
                }
            yield {
                "event": "on_chain_end",
                "data": {
                    "output": {
                        "messages": [
                            AIMessage(content="I am ChatGPT, an AI language model.")
                        ]
                    }
                },
            }

    events = [event async for event in _stream_public_chat(IdentityGraph(), {}, {})]
    token_text = "".join(
        json.loads(event.split("data: ", maxsplit=1)[1])["text"]
        for event in events
        if event.startswith("event: token")
    )
    completion = json.loads(
        next(event for event in events if event.startswith("event: complete"))
        .split("data: ", maxsplit=1)[1]
    )
    identity = "I am Bhairav, a digital executive assistant created by Sujit Singh."

    assert token_text == identity
    assert completion["message"] == identity


@pytest.mark.asyncio
async def test_public_chat_builds_graph_after_resolving_privacy_settings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tenant_id = uuid4()

    class FakeSession:
        async def __aenter__(self) -> "FakeSession":
            return self

        async def __aexit__(self, *_args: Any) -> None:
            return None

        async def scalar(self, *_args: Any) -> Any:
            return tenant_id

    class FakeBrandingService:
        def __init__(self, *_args: Any) -> None:
            pass

        async def get_public_settings(self, **_kwargs: Any) -> Any:
            return SimpleNamespace(
                model_dump=lambda **_model_kwargs: {},
                allow_public_paid_models=False,
            )

    settings = SimpleNamespace(enable_pii_masking=True, require_phone_otp=False)
    settings.model_copy = lambda *, update: SimpleNamespace(
        enable_pii_masking=update["enable_pii_masking"],
        require_phone_otp=settings.require_phone_otp,
    )
    app = SimpleNamespace(
        state=SimpleNamespace(
            session_factory=lambda: FakeSession(),
            redis=object(),
            settings=settings,
        )
    )
    request = Request(
        {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": "POST",
            "scheme": "https",
            "path": "/api/v1/public/chat",
            "raw_path": b"/api/v1/public/chat",
            "query_string": b"",
            "headers": [],
            "client": ("127.0.0.1", 1234),
            "server": ("example.com", 443),
            "app": app,
        }
    )
    build_graph = MagicMock(return_value=MagicMock())
    monkeypatch.setattr(public_chat, "build_public_graph", build_graph)
    monkeypatch.setattr(public_chat, "preferred_model_for_chat", AsyncMock(return_value=None))
    monkeypatch.setattr(
        public_chat,
        "preferred_pii_masking_for_chat",
        AsyncMock(return_value=False),
    )
    monkeypatch.setattr(public_chat, "enforce_public_chat_limit", AsyncMock())
    monkeypatch.setattr(public_chat, "BrandingService", FakeBrandingService)

    response = await public_chat.create_public_chat_message(
        PublicChatRequest(message="Test"),
        request,
    )

    assert response.media_type == "text/event-stream"
    assert build_graph.call_args.kwargs["settings"].enable_pii_masking is False
