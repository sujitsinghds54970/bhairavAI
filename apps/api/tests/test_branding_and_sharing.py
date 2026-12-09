import pytest
from pydantic import ValidationError

from src.schemas.branding import OwnerBrandingUpdate, SharedConversationCreate
from src.services.public_document_service import PublicDocumentService


def _branding_payload() -> dict[str, object]:
    return {
        "agent_name": "Astra",
        "creator_name": "Example Creator",
        "agent_description": "A helpful assistant.",
        "primary_color": "#14b8a6",
        "background_color": "#0b0d11",
        "accent_color": "#2dd4bf",
        "promo_content": "Welcome",
        "promo_target_url": "https://example.test/",
        "promo_video_url": None,
        "promo_is_active": True,
    }


def test_owner_branding_normalizes_colors_and_requires_https() -> None:
    settings = OwnerBrandingUpdate.model_validate(_branding_payload())

    assert settings.primary_color == "#14B8A6"
    assert settings.show_public_orb is False
    with pytest.raises(ValidationError, match="HTTPS"):
        OwnerBrandingUpdate.model_validate(
            {**_branding_payload(), "promo_target_url": "http://example.test/"}
        )


def test_active_promotion_requires_text_or_video() -> None:
    with pytest.raises(ValidationError, match="active promotion"):
        OwnerBrandingUpdate.model_validate(
            {
                **_branding_payload(),
                "promo_content": None,
                "promo_video_url": None,
            }
        )


def test_shared_conversation_restricts_roles_and_total_size() -> None:
    with pytest.raises(ValidationError, match="user or assistant"):
        SharedConversationCreate.model_validate(
            {"messages": [{"role": "system", "content": "private instructions"}]}
        )
    with pytest.raises(ValidationError, match="100,000 characters"):
        SharedConversationCreate.model_validate(
            {
                "messages": [
                    {"role": "user", "content": "x" * 20_000}
                    for _ in range(6)
                ]
            }
        )


@pytest.mark.asyncio
async def test_public_text_document_extraction_is_transient() -> None:
    text = await PublicDocumentService().extract_text("notes.txt", b"Useful notes.")

    assert text == "Useful notes."
