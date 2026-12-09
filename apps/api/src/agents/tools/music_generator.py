import asyncio
import base64
from urllib.parse import urlparse

import httpx

from src.core.config import Settings, get_settings

REPLICATE_PREDICTIONS_URL = "https://api.replicate.com/v1/models/meta/musicgen/predictions"
MAX_MUSIC_BYTES = 2_000_000
MAX_MUSIC_DURATION_SECONDS = 30
MUSIC_TIMEOUT_SECONDS = 180


async def generate_music(
    prompt: str,
    duration: int,
    settings: Settings | None = None,
) -> dict[str, str]:
    active_settings = settings or get_settings()
    if not active_settings.replicate_api_token:
        raise RuntimeError("Music generation is unavailable; configure REPLICATE_API_TOKEN.")
    if not prompt.strip() or len(prompt) > 2_000:
        raise ValueError("Music prompts must contain 1 to 2,000 characters.")
    if not 1 <= duration <= MAX_MUSIC_DURATION_SECONDS:
        raise ValueError(
            f"Music duration must be between 1 and {MAX_MUSIC_DURATION_SECONDS} seconds."
        )

    headers = {
        "Authorization": f"Token {active_settings.replicate_api_token}",
        "Content-Type": "application/json",
    }
    async with httpx.AsyncClient(timeout=70) as client:
        response = await client.post(
            REPLICATE_PREDICTIONS_URL,
            headers=headers,
            json={
                "input": {
                    "prompt": prompt.strip(),
                    "duration": duration,
                    "output_format": "mp3",
                }
            },
        )
        response.raise_for_status()
        prediction = response.json()
        deadline = asyncio.get_running_loop().time() + MUSIC_TIMEOUT_SECONDS
        while prediction.get("status") in {"starting", "processing"}:
            if asyncio.get_running_loop().time() >= deadline:
                raise TimeoutError("Music generation exceeded the 180-second time limit.")
            await asyncio.sleep(2)
            poll_url = prediction.get("urls", {}).get("get")
            if not isinstance(poll_url, str) or urlparse(poll_url).hostname != "api.replicate.com":
                raise RuntimeError("Replicate returned an invalid music prediction URL.")
            poll_response = await client.get(poll_url, headers=headers)
            poll_response.raise_for_status()
            prediction = poll_response.json()

        if prediction.get("status") != "succeeded":
            detail = prediction.get("error")
            raise RuntimeError(
                "Replicate music generation failed: "
                f"{str(detail or 'unknown provider error')[:500]}"
            )
        output = prediction.get("output")
        audio_url = output[0] if isinstance(output, list) and output else output
        audio_host = urlparse(audio_url).hostname if isinstance(audio_url, str) else None
        if (
            not isinstance(audio_url, str)
            or urlparse(audio_url).scheme != "https"
            or audio_host != "replicate.delivery"
            and not (audio_host and audio_host.endswith(".replicate.delivery"))
        ):
            raise RuntimeError("Replicate did not return a valid MP3 audio URL.")

        audio_bytes = bytearray()
        async with client.stream("GET", audio_url) as audio_response:
            audio_response.raise_for_status()
            async for chunk in audio_response.aiter_bytes():
                audio_bytes.extend(chunk)
                if len(audio_bytes) > MAX_MUSIC_BYTES:
                    raise ValueError("Generated music exceeds the 2 MB artifact size limit.")
    if not audio_bytes:
        raise RuntimeError("Replicate returned an empty audio file.")

    return {
        "filename": "generated-music.mp3",
        "mime_type": "audio/mpeg",
        "file_type": "audio/mpeg",
        "data_base64": base64.b64encode(audio_bytes).decode("ascii"),
    }
