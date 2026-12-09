from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException, Request
from pydantic import ValidationError

from src.api.v1.routes.tts import SpeechRequest, speak_text
from src.core.config import Settings
from src.services.tts_service import synthesize_speech


def test_speech_request_requires_nonempty_bounded_text() -> None:
    with pytest.raises(ValidationError):
        SpeechRequest(text="   ")
    with pytest.raises(ValidationError):
        SpeechRequest(text="x" * 4001)


@pytest.mark.asyncio
async def test_synthesis_requires_a_provider_key() -> None:
    with pytest.raises(ValueError, match="OPENAI_API_KEY"):
        await synthesize_speech("Hello", Settings(_env_file=None, openai_api_key=""))


@pytest.mark.asyncio
async def test_synthesis_falls_back_to_openai_when_groq_key_is_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}

    class FakeSpeech:
        async def create(self, **kwargs: object) -> SimpleNamespace:
            captured.update(kwargs)
            return SimpleNamespace(content=b"mp3-audio")

    class FakeClient:
        audio = SimpleNamespace(speech=FakeSpeech())

        def __init__(self, *, api_key: str) -> None:
            assert api_key == "test-key"

        async def __aenter__(self) -> "FakeClient":
            return self

        async def __aexit__(self, *_args: object) -> None:
            return None

    monkeypatch.setattr("src.services.tts_service.AsyncOpenAI", FakeClient)
    audio = await synthesize_speech(
        "Hello Bhairav.",
        Settings(_env_file=None, openai_api_key="test-key"),
    )

    assert audio == b"mp3-audio"
    assert captured == {
        "model": "tts-1-hd",
        "voice": "onyx",
        "input": "Hello Bhairav.",
        "speed": 0.95,
        "response_format": "mp3",
    }


@pytest.mark.asyncio
async def test_synthesis_uses_openai_even_when_groq_key_is_configured(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, str] = {}

    class FakeSpeech:
        async def create(self, **kwargs: str) -> SimpleNamespace:
            captured.update(kwargs)
            return SimpleNamespace(content=b"openai-mp3")

    class FakeClient:
        audio = SimpleNamespace(speech=FakeSpeech())

        def __init__(self, *, api_key: str) -> None:
            assert api_key == "openai-test-key"

        async def __aenter__(self) -> "FakeClient":
            return self

        async def __aexit__(self, *_args: object) -> None:
            return None

    monkeypatch.setattr("src.services.tts_service.AsyncOpenAI", FakeClient)
    audio = await synthesize_speech(
        "Hello Bhairav.",
        Settings(
            _env_file=None,
            groq_api_key="groq-test-key",
            openai_api_key="openai-test-key",
        ),
    )

    assert audio == b"openai-mp3"
    assert captured["model"] == "tts-1-hd"
    assert captured["voice"] == "onyx"
    assert captured["response_format"] == "mp3"


@pytest.mark.asyncio
async def test_speech_endpoint_returns_streamed_mp3(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = Settings(_env_file=None, openai_api_key="test-key")
    request = Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/api/v1/tts/speak",
            "headers": [],
            "app": SimpleNamespace(
                state=SimpleNamespace(settings=settings),
            ),
        }
    )

    async def fake_synthesize(text: str, _settings: Settings) -> bytes:
        assert text == "Hello Bhairav."
        return b"mp3-audio"

    monkeypatch.setattr("src.api.v1.routes.tts.synthesize_speech", fake_synthesize)
    response = await speak_text(SpeechRequest(text="Hello Bhairav."), request, uuid4())

    assert response.media_type == "audio/mpeg"
    assert await anext(response.body_iterator) == b"mp3-audio"


@pytest.mark.asyncio
async def test_speech_endpoint_reports_missing_key() -> None:
    settings = Settings(_env_file=None, openai_api_key="", groq_api_key="groq-test-key")
    request = Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/api/v1/tts/speak",
            "headers": [],
            "app": SimpleNamespace(state=SimpleNamespace(settings=settings)),
        }
    )

    with pytest.raises(HTTPException) as error:
        await speak_text(SpeechRequest(text="Hello"), request, uuid4())

    assert error.value.status_code == 503
