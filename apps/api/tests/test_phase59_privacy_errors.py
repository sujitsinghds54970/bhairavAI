from src.core.privacy import PrivacySanitizer
from src.services.chat_service import _stream_error_details
from src.utils.text_cleaner import strip_markdown


def test_privacy_sanitizer_masks_and_restores():
    sanitizer = PrivacySanitizer(enabled=True)
    sanitized = sanitizer.sanitize_prompt(
        "Call Arun on 9876543210 or arun@example.com."
    )

    assert "<PHONE_NUMBER>" in sanitized
    assert "<EMAIL>" in sanitized
    assert "9876543210" not in sanitized
    assert "arun@example.com" not in sanitized
    assert sanitizer.restore_prompt(
        "I will call <PHONE_NUMBER> and email <EMAIL>."
    ) == "I will call 9876543210 and email arun@example.com."


def test_markdown_is_removed():
    assert strip_markdown("**Hello**\n### Section\n---\n\n\nText") == (
        "Hello\nSection\n\nText"
    )


def test_provider_503_is_user_safe():
    class ProviderUnavailable(Exception):
        status_code = 503

    payload = _stream_error_details(ProviderUnavailable("internal provider payload"))

    assert payload["code"] == "provider_unavailable"
    assert payload["content"] == (
        "The model provider is temporarily unavailable due to high demand. "
        "Please try again shortly."
    )
    assert "internal provider payload" not in payload["content"]
