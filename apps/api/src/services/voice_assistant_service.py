import base64
import wave
from collections.abc import AsyncIterator
from io import BytesIO
from typing import Any
from uuid import UUID

import numpy as np
from langchain_core.messages import HumanMessage
from openai import APIError, AsyncOpenAI
from sqlalchemy.ext.asyncio import async_sessionmaker

from src.core.logging import get_logger

VOICE_SAMPLE_RATE = 16_000
logger = get_logger(__name__)


class VoiceAssistantService:
    def __init__(self, openai_api_key: str) -> None:
        self._openai = AsyncOpenAI(api_key=openai_api_key)

    async def close(self) -> None:
        await self._openai.close()

    @staticmethod
    def load_vad_model() -> Any:
        from silero_vad import load_silero_vad

        return load_silero_vad(onnx=True)

    @staticmethod
    def speech_probability(model: Any, pcm16_frame: bytes) -> float:
        import torch

        samples = np.frombuffer(pcm16_frame, dtype="<i2").astype(np.float32) / 32768
        result = model(torch.from_numpy(samples.copy()), VOICE_SAMPLE_RATE)
        if hasattr(result, "item"):
            return float(result.item())
        return float(np.asarray(result).reshape(-1)[0])

    async def process_utterance(
        self,
        audio: bytes,
        *,
        graph: Any,
        session_factory: async_sessionmaker,
        redis_client: Any,
        conversation_id: UUID,
        user_id: UUID,
        tenant_id: UUID,
        user_role: str,
        allowed_agents: list[str],
        allowed_tools: list[str],
        thread_id: str,
    ) -> AsyncIterator[dict[str, Any]]:
        yield {"type": "status", "state": "processing"}
        wav_buffer = BytesIO()
        with wave.open(wav_buffer, "wb") as wav_file:
            wav_file.setnchannels(1)
            wav_file.setsampwidth(2)
            wav_file.setframerate(VOICE_SAMPLE_RATE)
            wav_file.writeframes(audio)

        try:
            transcription = await self._openai.audio.transcriptions.create(
                model="whisper-1",
                file=("voice.wav", wav_buffer.getvalue(), "audio/wav"),
            )
        except APIError as exc:
            logger.warning("voice_transcription_failed", error_type=type(exc).__name__)
            yield {"type": "notice", "message": "I didn't catch that. Please try again."}
            yield {"type": "status", "state": "listening"}
            return
        task = transcription.text.strip()
        if not task:
            yield {"type": "notice", "message": "I didn't catch that. Please try again."}
            yield {"type": "status", "state": "listening"}
            return
        yield {"type": "transcript", "text": task}

        graph_input = {
            "messages": [HumanMessage(content=task)],
            "artifacts": [],
            "task": task,
            "image_data": "",
            "business_id": "",
            "tenant_id": str(tenant_id),
            "user_id": str(user_id),
            "conversation_id": str(conversation_id),
            "user_role": user_role,
            "dataset_files": [],
            "allowed_agents": allowed_agents,
            "allowed_tools": allowed_tools,
            "risk_level": "low",
            "requires_approval": False,
            "pending_action": {},
            "approval_id": "",
            "memory_context": "",
            "tool_results": [],
            "audit_trail": [],
        }
        result = await graph.ainvoke(
            graph_input,
            config={
                "configurable": {
                    "thread_id": thread_id,
                    "session_factory": session_factory,
                    "actor_user_id": str(user_id),
                    "conversation_id": str(conversation_id),
                    "business_id": "",
                    "tenant_id": str(tenant_id),
                    "redis_client": redis_client,
                },
                "recursion_limit": 15,
            },
        )
        if "__interrupt__" in result:
            approval_id = None
            for interruption in result["__interrupt__"]:
                value = getattr(interruption, "value", None)
                if isinstance(value, dict) and isinstance(value.get("approval_id"), str):
                    approval_id = value["approval_id"]
                    break
            yield {
                "type": "approval_required",
                "approval_id": approval_id,
                "message": "This action is waiting for approval in the dashboard.",
            }
            yield {"type": "audio.complete"}
            return

        messages = result.get("messages", [])
        answer = next(
            (
                item.content
                for item in reversed(messages)
                if getattr(item, "type", None) == "ai" and isinstance(item.content, str)
            ),
            "",
        )
        if not answer.strip():
            yield {"type": "error", "message": "The assistant did not return a voice response."}
            return

        yield {"type": "status", "state": "speaking"}
        async with self._openai.audio.speech.with_streaming_response.create(
            model="tts-1-hd",
            voice="onyx",
            input=answer,
            response_format="pcm",
        ) as response:
            async for chunk in response.iter_bytes(chunk_size=12_000):
                yield {
                    "type": "audio.chunk",
                    "audio": base64.b64encode(chunk).decode("ascii"),
                }
        yield {"type": "audio.complete"}
