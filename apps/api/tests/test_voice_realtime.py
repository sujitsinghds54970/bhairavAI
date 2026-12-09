import asyncio
import inspect
import json
import socket
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from pydantic import ValidationError

from src.api.v1.routes import voice
from src.core.config import Settings
from src.core.rbac import UserRole
from src.services.voice_assistant_service import VoiceAssistantService


def test_owner_voice_presence_rejects_elevated_or_public_roles() -> None:
    assert voice._is_owner_voice_role(UserRole.OWNER)
    assert not voice._is_owner_voice_role(UserRole.ADMIN)
    assert not voice._is_owner_voice_role(UserRole.MANAGER)
    assert not voice._is_owner_voice_role(UserRole.MEMBER)
    assert not voice._is_owner_voice_role(UserRole.PUBLIC)


def test_hey_bhairav_model_is_not_silently_substituted() -> None:
    metadata_path = (
        Path(__file__).resolve().parents[3] / "apps/web/public/models/wake-word.json"
    )
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    assert metadata["enabled"] is False
    assert metadata["phrase"] is None
    assert metadata["model_file"] is None
    assert metadata["engine"] == "porcupine"
    assert metadata["model_format"] == "ppn"
    assert metadata["target_platform"] == "web-wasm"


@pytest.mark.asyncio
async def test_legacy_voice_login_endpoints_cannot_issue_sessions() -> None:
    from src.api.v1.routes.auth import verify_voice_login, voice_login

    verify_voice_login_impl = inspect.unwrap(verify_voice_login)
    voice_login_impl = inspect.unwrap(voice_login)
    with pytest.raises(HTTPException) as voice_verify_error:
        await verify_voice_login_impl(SimpleNamespace(), SimpleNamespace())
    assert voice_verify_error.value.status_code == 410

    with pytest.raises(HTTPException) as voice_login_error:
        await voice_login_impl(SimpleNamespace(), SimpleNamespace())
    assert voice_login_error.value.status_code == 410


def test_realtime_endpoint_requires_secure_websocket_url() -> None:
    settings = Settings(openai_realtime_url="wss://realtime.example.test/v1/realtime")
    assert settings.openai_realtime_url == "wss://realtime.example.test/v1/realtime"

    with pytest.raises(ValidationError, match="OPENAI_REALTIME_URL"):
        Settings(openai_realtime_url="ws://realtime.example.test/v1/realtime")


def test_silero_voice_probability_uses_16khz_frame() -> None:
    class FakeVad:
        def __call__(self, audio: Any, sample_rate: int) -> float:
            assert audio.shape == (512,)
            assert sample_rate == 16_000
            return 0.25

    assert (
        VoiceAssistantService.speech_probability(
            FakeVad(),
            np.zeros(512, dtype="<i2").tobytes(),
        )
        == 0.25
    )


def test_voice_assistant_reports_empty_transcription(
    monkeypatch: Any,
) -> None:
    service = VoiceAssistantService("test-key")

    async def create_transcription(**_kwargs: Any) -> Any:
        return SimpleNamespace(text=" ")

    monkeypatch.setattr(
        service._openai.audio.transcriptions,
        "create",
        create_transcription,
    )

    async def collect_events() -> list[dict[str, Any]]:
        return [
            event
            async for event in service.process_utterance(
                np.zeros(512, dtype="<i2").tobytes(),
                graph=None,
                session_factory=None,
                redis_client=None,
                conversation_id=None,
                user_id=None,
                tenant_id=None,
                user_role="user",
                allowed_agents=[],
                allowed_tools=[],
                thread_id="voice-test",
            )
        ]

    events = asyncio.run(collect_events())
    assert events == [
        {"type": "status", "state": "processing"},
        {"type": "notice", "message": "I didn't catch that. Please try again."},
        {"type": "status", "state": "listening"},
    ]


def test_voice_websocket_configures_openai_and_forwards_audio_and_interrupt(
    monkeypatch: Any,
) -> None:
    class FakeRealtimeSocket:
        def __init__(self) -> None:
            self.sent: list[dict[str, Any]] = []
            self.events: asyncio.Queue[str | None] = asyncio.Queue()
            self.events.put_nowait(json.dumps({"type": "session.created"}))

        async def send(self, message: str) -> None:
            event = json.loads(message)
            self.sent.append(event)
            if event["type"] == "session.update":
                await self.events.put(
                    json.dumps({"type": "session.updated", "session": event["session"]})
                )
                return
            await self.events.put(json.dumps({"type": "echo", "event": event}))
            if event["type"] == "response.create":
                await self.events.put(
                    json.dumps(
                        {
                            "type": "response.output_audio.delta",
                            "delta": "cGNh",
                        }
                    )
                )
                await self.events.put(
                    json.dumps(
                        {
                            "type": "response.output_audio_transcript.delta",
                            "delta": "Hello",
                        }
                    )
                )
                await self.events.put(
                    json.dumps(
                        {
                            "type": "response.output_text.delta",
                            "delta": "Hello",
                        }
                    )
                )
                await self.events.put(
                    json.dumps(
                        {
                            "type": "conversation.item.input_audio_transcription.delta",
                            "delta": "Question",
                        }
                    )
                )

        async def recv(self) -> str:
            event = await self.events.get()
            if event is None:
                raise StopAsyncIteration
            return event

        def __aiter__(self) -> "FakeRealtimeSocket":
            return self

        async def __anext__(self) -> str:
            event = await self.events.get()
            if event is None:
                raise StopAsyncIteration
            return event

        async def close(self) -> None:
            await self.events.put(None)

    upstream = FakeRealtimeSocket()
    connect_args: dict[str, Any] = {}

    async def connect(url: str, **kwargs: Any) -> FakeRealtimeSocket:
        connect_args["url"] = url
        connect_args.update(kwargs)
        return upstream

    async def authenticated(_websocket: Any) -> bool:
        return True

    monkeypatch.setattr(voice, "_authenticate_voice_socket", authenticated)
    monkeypatch.setattr(voice.websockets, "connect", connect)

    app = FastAPI()
    realtime_url = "wss://realtime.example.test/v1/realtime?model=test-model"
    app.state.settings = SimpleNamespace(
        openai_api_key="test-key",
        openai_realtime_url=realtime_url,
    )
    app.include_router(voice.router, prefix="/api/v1/voice")
    with TestClient(app) as client:
        with client.websocket_connect("/api/v1/voice/stream?tenant_id=test") as websocket:
            assert websocket.receive_json() == {"type": "voice.connected"}
            websocket.send_json(
                {"type": "input_audio_buffer.append", "audio": "cGNh"}
            )
            forwarded = websocket.receive_json()
            assert forwarded["type"] == "echo"
            assert forwarded["event"]["audio"] == "cGNh"
            websocket.send_json({"type": "response.cancel"})
            interrupted = websocket.receive_json()
            assert interrupted["event"]["type"] == "response.cancel"
            websocket.send_json({"type": "response.create"})
            assert websocket.receive_json()["event"]["type"] == "response.create"
            assert websocket.receive_json() == {
                "type": "response.output_audio.delta",
                "delta": "cGNh",
            }
            assert websocket.receive_json() == {
                "type": "response.output_audio_transcript.delta",
                "delta": "Hello",
            }
            assert websocket.receive_json() == {
                "type": "response.output_text.delta",
                "delta": "Hello",
            }
            assert websocket.receive_json() == {
                "type": "conversation.item.input_audio_transcription.delta",
                "delta": "Question",
            }
            websocket.send_json({"type": "response.create"})
            assert websocket.receive_json()["event"]["type"] == "response.create"
            for _ in range(4):
                websocket.receive_json()

    session = next(event for event in upstream.sent if event["type"] == "session.update")
    assert session["session"]["type"] == "realtime"
    assert session["session"]["model"] == "gpt-realtime-2.1"
    assert session["session"]["output_modalities"] == ["audio"]
    assert session["session"]["audio"]["input"]["format"] == {
        "type": "audio/pcm",
        "rate": 24_000,
    }
    assert session["session"]["audio"]["output"] == {
        "format": {"type": "audio/pcm", "rate": 24_000},
        "voice": "ash",
    }
    assert "voice" not in session["session"]
    assert upstream.sent[0]["type"] == "session.update"
    assert sum(event["type"] == "session.update" for event in upstream.sent) == 1
    assert session["session"]["audio"]["input"]["turn_detection"]["type"] == "server_vad"
    assert (
        session["session"]["audio"]["input"]["turn_detection"]["interrupt_response"] is True
    )
    assert connect_args["url"] == realtime_url
    assert connect_args["additional_headers"]["Authorization"] == "Bearer test-key"


def test_voice_websocket_explains_realtime_dns_failure(monkeypatch: Any) -> None:
    async def authenticated(_websocket: Any) -> bool:
        return True

    async def fail_to_resolve(*_args: Any, **_kwargs: Any) -> Any:
        raise socket.gaierror(-2, "Name or service not known")

    monkeypatch.setattr(voice, "_authenticate_voice_socket", authenticated)
    monkeypatch.setattr(voice.websockets, "connect", fail_to_resolve)

    app = FastAPI()
    app.state.settings = SimpleNamespace(
        openai_api_key="test-key",
        openai_realtime_url="wss://realtime.example.test/v1/realtime?model=test-model",
    )
    app.include_router(voice.router, prefix="/api/v1/voice")
    with TestClient(app) as client:
        with client.websocket_connect("/api/v1/voice/stream?tenant_id=test") as websocket:
            response = websocket.receive_json()
            assert response["type"] == "error"
            assert "DNS/network access" in response["message"]
            assert "OPENAI_REALTIME_URL" in response["message"]


def test_voice_websocket_explains_authentication_failure(monkeypatch: Any) -> None:
    async def unauthenticated(_websocket: Any) -> bool:
        return False

    monkeypatch.setattr(voice, "_authenticate_voice_socket", unauthenticated)
    app = FastAPI()
    app.state.settings = SimpleNamespace(openai_api_key="test-key")
    app.include_router(voice.router, prefix="/api/v1/voice")
    with TestClient(app) as client:
        with client.websocket_connect("/api/v1/voice/stream?tenant_id=test") as websocket:
            response = websocket.receive_json()
            assert response["type"] == "error"
            assert "authentication failed" in response["message"].lower()


def test_voice_websocket_explains_missing_openai_configuration(
    monkeypatch: Any,
) -> None:
    async def authenticated(_websocket: Any) -> bool:
        return True

    monkeypatch.setattr(voice, "_authenticate_voice_socket", authenticated)
    app = FastAPI()
    app.state.settings = SimpleNamespace(openai_api_key="")
    app.include_router(voice.router, prefix="/api/v1/voice")
    with TestClient(app) as client:
        with client.websocket_connect("/api/v1/voice/stream?tenant_id=test") as websocket:
            response = websocket.receive_json()
            assert response["type"] == "error"
            assert "OPENAI_API_KEY" in response["message"]


def test_public_voice_websocket_respects_owner_setting(monkeypatch: Any) -> None:
    async def authenticated(websocket: Any) -> bool:
        websocket.scope.setdefault("state", {})["voice_claims"] = {
            "sub": "00000000-0000-0000-0000-000000000002",
            "role": "PUBLIC",
        }
        return True

    class DisabledBranding:
        def __init__(self, _session_factory: Any) -> None:
            pass

        async def get_public_settings(self) -> Any:
            return SimpleNamespace(allow_public_voice=False)

    monkeypatch.setattr(voice, "_authenticate_voice_socket", authenticated)
    monkeypatch.setattr(voice, "BrandingService", DisabledBranding)
    app = FastAPI()
    app.state.settings = SimpleNamespace(openai_api_key="test-key")
    app.state.session_factory = object()
    app.include_router(voice.router, prefix="/api/v1/voice")
    with TestClient(app) as client:
        with client.websocket_connect(
            "/api/v1/voice/stream?tenant_id=00000000-0000-0000-0000-000000000003"
        ) as websocket:
            response = websocket.receive_json()
            assert response["type"] == "error"
            assert "disabled by the Owner" in response["message"]


def test_public_voice_websocket_enforces_session_rate_limit(monkeypatch: Any) -> None:
    async def authenticated(websocket: Any) -> bool:
        websocket.scope.setdefault("state", {})["voice_claims"] = {
            "sub": "00000000-0000-0000-0000-000000000002",
            "role": "MEMBER",
        }
        return True

    class EnabledBranding:
        def __init__(self, _session_factory: Any) -> None:
            pass

        async def get_public_settings(self) -> Any:
            return SimpleNamespace(allow_public_voice=True)

    class LimitedRedis:
        async def set(self, key: str, value: str, *, ex: int, nx: bool) -> bool:
            assert key == (
                "public:voice:session:00000000-0000-0000-0000-000000000003:"
                "00000000-0000-0000-0000-000000000002"
            )
            assert value == "1"
            assert ex == 600
            assert nx is True
            return False

    monkeypatch.setattr(voice, "_authenticate_voice_socket", authenticated)
    monkeypatch.setattr(voice, "BrandingService", EnabledBranding)
    app = FastAPI()
    app.state.settings = SimpleNamespace(openai_api_key="test-key")
    app.state.session_factory = object()
    app.state.redis = LimitedRedis()
    app.include_router(voice.router, prefix="/api/v1/voice")
    with TestClient(app) as client:
        with client.websocket_connect(
            "/api/v1/voice/stream?tenant_id=00000000-0000-0000-0000-000000000003"
        ) as websocket:
            response = websocket.receive_json()
            assert response["type"] == "error"
            assert "limited to one five-minute session" in response["message"]


def test_voice_assistant_websocket_rejects_unauthenticated_client(
    monkeypatch: Any,
) -> None:
    async def unauthenticated(_websocket: Any, *, owner_only: bool = False) -> bool:
        assert owner_only is True
        return False

    monkeypatch.setattr(voice, "_authenticate_voice_socket", unauthenticated)
    app = FastAPI()
    app.state.settings = SimpleNamespace(openai_api_key="test-key")
    app.include_router(voice.router, prefix="/api/v1/voice")
    with TestClient(app) as client:
        with client.websocket_connect(
            "/api/v1/voice/ws/voice-assistant?tenant_id=test"
        ) as websocket:
            response = websocket.receive_json()
            assert response["type"] == "error"
            assert "authentication failed" in response["message"].lower()


def test_voice_assistant_websocket_explains_missing_openai_configuration(
    monkeypatch: Any,
) -> None:
    async def authenticated(_websocket: Any, *, owner_only: bool = False) -> bool:
        assert owner_only is True
        return True

    monkeypatch.setattr(voice, "_authenticate_voice_socket", authenticated)
    app = FastAPI()
    app.state.settings = SimpleNamespace(openai_api_key="")
    app.include_router(voice.router, prefix="/api/v1/voice")
    with TestClient(app) as client:
        with client.websocket_connect(
            "/api/v1/voice/ws/voice-assistant?tenant_id=test"
        ) as websocket:
            response = websocket.receive_json()
            assert response["type"] == "error"
            assert "OPENAI_API_KEY" in response["message"]
