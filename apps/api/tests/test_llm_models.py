from typing import Literal

import pytest
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.runnables import RunnableLambda
from langchain_groq import ChatGroq
from langchain_openai import ChatOpenAI
from pydantic import BaseModel

from src.agents.models import create_chat_model
from src.core.config import Settings


class StructuredResponse(BaseModel):
    answer: str


Provider = Literal["groq", "openai"]


@pytest.mark.parametrize(
    ("provider", "groq_api_key", "openai_api_key", "expected_type", "expected_model"),
    [
        ("groq", "test-groq-key", "", ChatGroq, "openai/gpt-oss-120b"),
        ("openai", "", "test-openai-key", ChatOpenAI, "gpt-4o"),
    ],
)
def test_provider_factory_supports_structured_output(
    provider: Provider,
    groq_api_key: str,
    openai_api_key: str,
    expected_type: type[BaseChatModel],
    expected_model: str,
) -> None:
    settings = Settings(
        _env_file=None,
        llm_provider=provider,
        groq_api_key=groq_api_key,
        openai_api_key=openai_api_key,
    )

    model = create_chat_model("ignored", settings)

    assert isinstance(model, expected_type)
    assert model.model_name == expected_model
    assert model.with_structured_output(StructuredResponse) is not None
    if provider == "openai":
        assert model.request_timeout == 60


@pytest.mark.parametrize(
    ("provider", "settings_kwargs"),
    [
        ("groq", {}),
        ("openai", {}),
    ],
)
def test_provider_factory_requires_configured_api_key(
    provider: Provider,
    settings_kwargs: dict[str, str],
) -> None:
    settings = Settings(
        _env_file=None,
        llm_provider=provider,
        **settings_kwargs,
    )

    with pytest.raises(ValueError, match="No configured model API keys"):
        create_chat_model("ignored", settings)


def test_openai_bad_request_uses_configured_groq_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import src.agents.models as models

    class SimulatedBadRequestError(Exception):
        pass

    def reject_request(_value: str) -> str:
        raise SimulatedBadRequestError("invalid OpenAI request")

    monkeypatch.setattr(models, "BadRequestError", SimulatedBadRequestError)
    settings = Settings(
        _env_file=None,
        llm_provider="openai",
        openai_api_key="test-openai-key",
        groq_api_key="test-groq-key",
    )
    primary = RunnableLambda(reject_request)
    fallback = RunnableLambda(lambda _value: "Groq response")

    result = models.with_openai_bad_request_fallback(primary, fallback, settings).invoke("hello")

    assert result == "Groq response"


def test_openai_bad_request_does_not_use_groq_for_vision(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import src.agents.models as models

    class SimulatedBadRequestError(Exception):
        pass

    def reject_request(_value: str) -> str:
        raise SimulatedBadRequestError("vision request")

    monkeypatch.setattr(models, "BadRequestError", SimulatedBadRequestError)
    settings = Settings(
        _env_file=None,
        llm_provider="openai",
        openai_api_key="test-openai-key",
        groq_api_key="test-groq-key",
    )

    model = models.with_openai_bad_request_fallback(
        RunnableLambda(reject_request),
        RunnableLambda(lambda _value: "must not run"),
        settings,
        supports_vision=True,
    )

    with pytest.raises(SimulatedBadRequestError):
        model.invoke("image request")
