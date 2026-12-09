import pytest
from pydantic import ValidationError

from src.core.privacy import PrivacySanitizer
from src.schemas.billing import SubscriptionPlanWrite
from src.schemas.feedback import FeedbackCreate


def test_paid_subscription_plan_requires_a_stripe_price_id() -> None:
    with pytest.raises(ValidationError, match="Paid plans require a Stripe Price ID"):
        SubscriptionPlanWrite(
            name="Pro",
            price_cents=1200,
            currency="USD",
            stripe_price_id=None,
        )


def test_free_subscription_plan_does_not_require_a_stripe_price() -> None:
    plan = SubscriptionPlanWrite(name="Free", price_cents=0, currency="USD")

    assert plan.currency == "usd"
    assert plan.stripe_price_id is None


def test_edit_feedback_requires_an_edited_response() -> None:
    with pytest.raises(ValidationError, match="An edited response is required"):
        FeedbackCreate(
            conversation_id="00000000-0000-0000-0000-000000000001",
            prompt="Explain this",
            response="Here is the answer",
            rating="edited",
        )


def test_feedback_training_text_redacts_personal_data() -> None:
    sanitizer = PrivacySanitizer(enabled=True)
    prompt = sanitizer.sanitize_prompt("My name is Priya Sharma, email priya@example.com.")
    response = sanitizer.sanitize_prompt("Call me at +91 9876543210.")

    assert "Priya Sharma" not in prompt
    assert "priya@example.com" not in prompt
    assert "9876543210" not in response
    assert "<PERSON>" in prompt
    assert "<EMAIL>" in prompt
    assert "<PHONE_NUMBER>" in response
