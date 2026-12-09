import base64
import json
from urllib.parse import quote

import httpx
from openai import APIStatusError, AsyncOpenAI
from pydantic import SecretStr
from redis.asyncio import Redis

from src.core.config import Settings, get_settings
from src.core.logging import get_logger

MAX_IMAGE_BYTES = 5_000_000
logger = get_logger(__name__)


class ImageGenerationError(RuntimeError):
    pass


def _image_artifact(image_bytes: bytes, mime_type: str) -> dict[str, str]:
    if not image_bytes:
        raise ImageGenerationError("The image provider returned an empty image.")
    if len(image_bytes) > MAX_IMAGE_BYTES:
        raise ImageGenerationError("The generated image exceeds the artifact size limit.")
    if mime_type not in {"image/png", "image/jpeg", "image/webp"}:
        raise ImageGenerationError("The image provider returned an unsupported image format.")
    extension = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}[mime_type]
    return {
        "filename": f"generated-image.{extension}",
        "mime_type": mime_type,
        "file_type": mime_type,
        "data_base64": base64.b64encode(image_bytes).decode("ascii"),
    }


async def _generate_cloudflare_image(prompt: str, settings: Settings) -> dict[str, str]:
    url = (
        "https://api.cloudflare.com/client/v4/accounts/"
        f"{settings.cloudflare_account_id}/ai/run/@cf/black-forest-labs/flux-1-schnell"
    )
    async with httpx.AsyncClient(timeout=90.0) as client:
        response = await client.post(
            url,
            headers={"Authorization": f"Bearer {settings.cloudflare_api_token}"},
            json={"prompt": prompt, "num_steps": 4},
        )
    response.raise_for_status()
    content_type = response.headers.get("content-type", "").split(";", 1)[0].lower()
    if content_type.startswith("image/"):
        return _image_artifact(response.content, content_type)
    try:
        payload = response.json()
    except json.JSONDecodeError as exc:
        raise ImageGenerationError("Cloudflare returned an invalid image response.") from exc
    result = payload.get("result") if isinstance(payload, dict) else None
    encoded = result.get("image") if isinstance(result, dict) else None
    if not isinstance(encoded, str) or not encoded:
        raise ImageGenerationError("Cloudflare returned no generated image.")
    try:
        image_bytes = base64.b64decode(encoded, validate=True)
    except ValueError as exc:
        raise ImageGenerationError("Cloudflare returned an invalid image payload.") from exc
    return _image_artifact(image_bytes, "image/png")


async def _generate_pollinations_image(
    prompt: str,
    *,
    no_logo: bool = False,
) -> dict[str, str]:
    url = f"https://image.pollinations.ai/prompt/{quote(prompt, safe='')}"
    async with httpx.AsyncClient(timeout=90.0, follow_redirects=False) as client:
        response = await client.get(
            url,
            params={
                "model": "flux",
                "width": 1024,
                "height": 1024,
                "nologo": str(no_logo).lower(),
            },
            headers={"Accept": "image/png,image/jpeg,image/webp"},
        )
    response.raise_for_status()
    mime_type = response.headers.get("content-type", "").split(";", 1)[0].lower()
    return _image_artifact(response.content, mime_type)


async def _generate_public_image(
    prompt: str,
    settings: Settings,
    *,
    allow_paid_models: bool,
) -> dict[str, str]:
    if allow_paid_models and settings.cloudflare_account_id and settings.cloudflare_api_token:
        try:
            return await _generate_cloudflare_image(prompt, settings)
        except (httpx.HTTPError, ImageGenerationError) as exc:
            logger.warning(
                "cloudflare_image_generation_failed",
                error_type=type(exc).__name__,
            )
    if allow_paid_models and settings.openai_api_key:
        return await _generate_openai_image(prompt, settings)
    if allow_paid_models:
        raise ImageGenerationError(
            "Paid public image generation is enabled, but no paid image provider is configured."
        )
    try:
        return await _generate_pollinations_image(prompt, no_logo=False)
    except (httpx.HTTPError, ImageGenerationError) as exc:
        raise ImageGenerationError(
            f"Public image providers are unavailable: {type(exc).__name__}."
        ) from exc


async def generate_image(
    prompt: str,
    settings: Settings | None = None,
    *,
    public_user: bool = False,
    public_pro: bool = False,
    allow_public_paid_models: bool = False,
    redis_client: Redis | None = None,
    rate_limit_key: str = "",
) -> dict[str, str]:
    """Generate an owner image with OpenAI or a public image with a free provider."""
    normalized_prompt = prompt.strip()
    if not normalized_prompt or len(normalized_prompt) > 4_000:
        raise ValueError("Image prompts must contain 1 to 4,000 characters.")
    active_settings = settings or get_settings()
    if public_user:
        if not public_pro:
            if redis_client is None or not rate_limit_key:
                raise RuntimeError("Public image generation requires a rate-limit context.")
            reserved = await redis_client.set(
                f"public:image:{rate_limit_key}",
                "1",
                ex=60 * 60 * 24,
                nx=True,
            )
            if not reserved:
                raise ImageGenerationError("Free accounts can generate 1 image per day.")
        return await _generate_public_image(
            normalized_prompt,
            active_settings,
            allow_paid_models=allow_public_paid_models,
        )

    if not active_settings.openai_api_key:
        raise RuntimeError("Image generation requires OPENAI_API_KEY.")

    return await _generate_openai_image(normalized_prompt, active_settings)


async def _generate_openai_image(
    prompt: str,
    settings: Settings,
) -> dict[str, str]:
    if not settings.openai_api_key:
        raise ImageGenerationError("OpenAI image generation requires OPENAI_API_KEY.")
    client = AsyncOpenAI(
        api_key=SecretStr(settings.openai_api_key).get_secret_value(),
        timeout=150.0,
    )
    try:
        response = await client.images.generate(
            model="gpt-image-2",
            prompt=prompt,
            n=1,
            size="1024x1024",
        )
    except APIStatusError as exc:
        detail = str(exc).strip() or type(exc).__name__
        raise ImageGenerationError(
            f"OpenAI image generation failed ({exc.status_code}): {detail[:1_000]}"
        ) from exc
    except Exception as exc:
        detail = str(exc).strip() or type(exc).__name__
        raise ImageGenerationError(f"OpenAI image generation failed: {detail[:1_000]}") from exc
    finally:
        await client.close()

    image = response.data[0] if response.data else None
    if image is None:
        raise RuntimeError("OpenAI returned no image data.")
    encoded_image = getattr(image, "b64_json", None)
    if isinstance(encoded_image, str) and encoded_image:
        try:
            image_bytes = base64.b64decode(encoded_image, validate=True)
        except ValueError as exc:
            raise RuntimeError("OpenAI returned an invalid image payload.") from exc
        if not image_bytes:
            raise RuntimeError("OpenAI returned an empty image payload.")
        if len(image_bytes) > MAX_IMAGE_BYTES:
            raise RuntimeError("The generated image exceeds the artifact size limit.")
        return {
            "filename": "generated-image.png",
            "mime_type": "image/png",
            "file_type": "image/png",
            "data_base64": encoded_image,
        }

    image_url = getattr(image, "url", None)
    if isinstance(image_url, str) and image_url.startswith("https://"):
        return {
            "filename": "generated-image.png",
            "mime_type": "image/png",
            "file_type": "image/png",
            "file_url": image_url,
        }

    raise RuntimeError("OpenAI returned neither base64 image data nor a valid image URL.")
