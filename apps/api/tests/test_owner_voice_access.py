import pytest

from src.core.exceptions import AuthenticationError
from src.services.owner_voice_access_service import (
    normalize_private_sentence,
    validate_private_sentence,
)


@pytest.mark.parametrize(
    ("sentence", "normalized"),
    [
        ("  Keep   this sentence PRIVATE!  ", "keep this sentence private"),
        ("Café, keep the gate secure.", "café keep the gate secure"),
    ],
)
def test_private_sentence_normalization(sentence: str, normalized: str) -> None:
    assert normalize_private_sentence(sentence) == normalized


@pytest.mark.parametrize(
    "sentence",
    [
        "password",
        "open sesame",
        "Hey Bhairav, let's begin",
        "Hey Bhairav let's get to the work",
        "two words",
        "short",
    ],
)
def test_private_sentence_rejects_invalid_values(sentence: str) -> None:
    with pytest.raises(ValueError):
        validate_private_sentence(sentence)


def test_private_sentence_accepts_long_unpredictable_sentence() -> None:
    sentence = "Crimson lanterns guard the northern orbit"
    assert validate_private_sentence(sentence) == "crimson lanterns guard the northern orbit"


def test_generic_authentication_error_does_not_disclose_secret() -> None:
    exc = AuthenticationError("Verification was unsuccessful.")
    assert "password" not in str(exc).casefold()
