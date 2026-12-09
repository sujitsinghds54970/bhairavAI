import pytest

from src.agents.tools import image_generator
from src.core.config import Settings


@pytest.mark.asyncio
async def test_public_free_image_uses_pollinations_without_no_logo(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[bool] = []
    expected = {"filename": "free.png"}

    async def pollinations(
        _prompt: str,
        *,
        no_logo: bool = False,
    ) -> dict[str, str]:
        calls.append(no_logo)
        return expected

    monkeypatch.setattr(image_generator, "_generate_pollinations_image", pollinations)
    result = await image_generator._generate_public_image(
        "a landscape",
        Settings(_env_file=None),
        allow_paid_models=False,
    )

    assert result == expected
    assert calls == [False]


@pytest.mark.asyncio
async def test_public_paid_image_uses_configured_paid_provider(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []
    expected = {"filename": "paid.png"}

    async def cloudflare(_prompt: str, _settings: Settings) -> dict[str, str]:
        calls.append("cloudflare")
        return expected

    async def pollinations(
        _prompt: str,
        *,
        no_logo: bool = False,
    ) -> dict[str, str]:
        calls.append("pollinations")
        return {"filename": "free.png"}

    monkeypatch.setattr(image_generator, "_generate_cloudflare_image", cloudflare)
    monkeypatch.setattr(image_generator, "_generate_pollinations_image", pollinations)
    settings = Settings(
        _env_file=None,
        cloudflare_account_id="configured-account",
        cloudflare_api_token="configured-token",
    )
    result = await image_generator._generate_public_image(
        "a landscape",
        settings,
        allow_paid_models=True,
    )

    assert result == expected
    assert calls == ["cloudflare"]
