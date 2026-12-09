from openai import AsyncOpenAI

from src.core.config import Settings, get_settings

OPENAI_TTS_MODEL = "tts-1-hd"
OPENAI_TTS_VOICE = "onyx"
OPENAI_TTS_SPEED = 0.95


async def synthesize_speech(
    text: str,
    settings: Settings | None = None,
) -> bytes:
    active_settings = settings or get_settings()
    if not active_settings.openai_api_key:
        raise ValueError("Configure OPENAI_API_KEY for speech synthesis")

    async with AsyncOpenAI(api_key=active_settings.openai_api_key) as client:
        response = await client.audio.speech.create(
            model=OPENAI_TTS_MODEL,
            voice=OPENAI_TTS_VOICE,
            input=text,
            speed=OPENAI_TTS_SPEED,
            response_format="mp3",
        )
    return response.content
