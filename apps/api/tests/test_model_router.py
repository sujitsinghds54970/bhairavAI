import httpx
import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.runnables import RunnableLambda
from langchain_groq import ChatGroq
from langchain_openai import ChatOpenAI
from pydantic import BaseModel

from src.agents.models import ModelRouter
from src.agents.prompts import persona_system_message
from src.agents.specialists.specialist_agent import create_specialist_node
from src.agents.state import model_selection_role
from src.core.config import ModelPriority, Settings


class StructuredResponse(BaseModel):
    answer: str


def test_router_filters_missing_keys_and_preserves_configured_priority() -> None:
    settings = Settings(
        _env_file=None,
        openai_api_key="openai-test-key",
        deepseek_api_key="",
        groq_api_key="groq-test-key",
        model_priority_list=[
            ModelPriority(
                provider="openai",
                model="gpt-4o",
                env_key="OPENAI_API_KEY",
            ),
            ModelPriority(
                provider="deepseek",
                model="deepseek-chat",
                env_key="DEEPSEEK_API_KEY",
            ),
            ModelPriority(
                provider="groq",
                model="openai/gpt-oss-120b",
                env_key="GROQ_API_KEY",
            ),
        ],
    )

    router = ModelRouter(settings)
    configured = router._configured_models()

    assert [item.provider for item, _ in configured] == ["openai", "groq"]
    assert isinstance(configured[0][1], ChatOpenAI)
    assert isinstance(configured[1][1], ChatGroq)


def test_public_provider_models_enable_token_streaming() -> None:
    settings = Settings(
        _env_file=None,
        gemini_api_key="gemini-test-key",
        groq_api_key="groq-test-key",
        model_priority_list=[
            ModelPriority(provider="google", model="gemini-pro", env_key="GEMINI_API_KEY"),
            ModelPriority(
                provider="groq",
                model="openai/gpt-oss-120b",
                env_key="GROQ_API_KEY",
            ),
        ],
    )

    configured = ModelRouter(settings)._configured_models(role="PUBLIC")

    assert [getattr(model, "streaming", False) for _, model in configured] == [True, True]


def test_router_falls_back_after_a_transport_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = Settings(_env_file=None)
    router = ModelRouter(settings)
    primary = ModelPriority(
        provider="openai",
        model="gpt-4o",
        env_key="OPENAI_API_KEY",
    )
    fallback = ModelPriority(
        provider="groq",
        model="openai/gpt-oss-120b",
        env_key="GROQ_API_KEY",
    )

    def fail_with_transport_error(_input: str) -> str:
        del _input
        raise httpx.ConnectError(
            "provider unavailable",
            request=httpx.Request("GET", "https://provider.test"),
        )

    def return_fallback(_input: str) -> str:
        del _input
        return "fallback response"

    def fake_configured_models(
        *,
        supports_vision: bool = False,
        role: str | None = None,
        preferred_model: str | None = None,
    ) -> list[tuple[ModelPriority, RunnableLambda]]:
        del supports_vision, role, preferred_model
        return [
            (primary, RunnableLambda(fail_with_transport_error)),
            (fallback, RunnableLambda(return_fallback)),
        ]

    monkeypatch.setattr(
        router,
        "_configured_models",
        fake_configured_models,
    )

    result = router.get_llm_with_fallbacks().invoke("hello")

    assert result == "fallback response"


def test_structured_output_is_applied_before_fallback_composition() -> None:
    settings = Settings(
        _env_file=None,
        openai_api_key="openai-test-key",
        groq_api_key="groq-test-key",
    )

    runnable = ModelRouter(settings).get_llm_with_fallbacks(
        transform=lambda model: model.with_structured_output(StructuredResponse)
    )

    assert runnable is not None


def test_priority_list_is_loaded_from_json_environment_setting(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(
        "MODEL_PRIORITY_LIST",
        '[{"provider":"deepseek","model":"deepseek-chat","env_key":"DEEPSEEK_API_KEY"}]',
    )

    settings = Settings(_env_file=None)

    assert settings.model_priority_list == [
        ModelPriority(
            provider="deepseek",
            model="deepseek-chat",
            env_key="DEEPSEEK_API_KEY",
        )
    ]


def test_model_status_does_not_include_api_key_values() -> None:
    api_key = "private-test-key"
    router = ModelRouter(Settings(_env_file=None, openai_api_key=api_key))

    status = router.get_status()

    assert status["configured_primary"] == {"provider": "openai", "model": "gpt-4o"}
    assert api_key not in str(status)


def test_owner_role_prioritizes_gpt4o() -> None:
    settings = Settings(
        _env_file=None,
        openai_api_key="openai-test-key",
        groq_api_key="groq-test-key",
        model_priority_list=[
            ModelPriority(provider="groq", model="groq-model", env_key="GROQ_API_KEY"),
            ModelPriority(
                provider="openai",
                model="gpt-4o-mini",
                env_key="OPENAI_API_KEY",
            ),
        ],
    )

    router = ModelRouter(settings)
    configured = router._configured_models(role="OWNER")

    assert configured[0][0].model == "gpt-4o"
    assert configured[1][0].provider == "groq"
    assert router.get_llm_for_user("OWNER") is not None


def test_public_role_uses_gemini_or_groq_before_other_providers() -> None:
    settings = Settings(
        _env_file=None,
        openai_api_key="openai-test-key",
        gemini_api_key="gemini-test-key",
        groq_api_key="groq-test-key",
        model_priority_list=[
            ModelPriority(provider="openai", model="gpt-4o", env_key="OPENAI_API_KEY"),
            ModelPriority(provider="groq", model="groq-model", env_key="GROQ_API_KEY"),
            ModelPriority(
                provider="google",
                model="gemini-pro",
                env_key="GEMINI_API_KEY",
            ),
        ],
    )

    configured = ModelRouter(settings)._configured_models(role="PUBLIC")

    assert [priority.model for priority, _ in configured] == [
        "gemini-3.8-flash",
        "groq-model",
    ]
    assert ModelRouter(settings).get_llm_for_user("PUBLIC") is not None


def test_public_role_falls_back_to_groq_without_gemini() -> None:
    settings = Settings(
        _env_file=None,
        openai_api_key="openai-test-key",
        groq_api_key="groq-test-key",
        model_priority_list=[
            ModelPriority(provider="openai", model="gpt-4o", env_key="OPENAI_API_KEY"),
            ModelPriority(provider="groq", model="groq-model", env_key="GROQ_API_KEY"),
        ],
    )

    configured = ModelRouter(settings)._configured_models(role="PUBLIC")

    assert [priority.provider for priority, _ in configured] == ["groq"]


def test_member_role_uses_cost_effective_models() -> None:
    settings = Settings(
        _env_file=None,
        openai_api_key="openai-test-key",
        gemini_api_key="gemini-test-key",
        groq_api_key="groq-test-key",
        model_priority_list=[
            ModelPriority(provider="openai", model="gpt-4o", env_key="OPENAI_API_KEY"),
            ModelPriority(provider="groq", model="groq-model", env_key="GROQ_API_KEY"),
            ModelPriority(provider="google", model="gemini-pro", env_key="GEMINI_API_KEY"),
        ],
    )
    router = ModelRouter(settings)

    configured = router._configured_models(role="MEMBER")

    assert [priority.model for priority, _ in configured] == [
        "gemini-3.8-flash",
        "groq-model",
    ]
    assert router.get_llm_for_user("MEMBER") is not None


def test_public_role_requires_a_low_cost_provider() -> None:
    router = ModelRouter(
        Settings(
            _env_file=None,
            openai_api_key="openai-test-key",
            model_priority_list=[
                ModelPriority(provider="openai", model="gpt-4o", env_key="OPENAI_API_KEY"),
            ],
        )
    )

    with pytest.raises(ValueError, match="Gemini or Groq"):
        router.get_primary_model(role="PUBLIC")


def test_member_on_public_scope_uses_public_model_routing() -> None:
    assert model_selection_role(
        {"user_role": "MEMBER", "public_mode": True}
    ) == "PUBLIC"


def test_system_prompt_requires_clean_markdown_without_raw_html() -> None:
    message = persona_system_message("Additional task instructions.")
    content = str(message.content)

    assert "clean, readable Markdown" in content
    assert "valid Markdown table syntax" in content
    assert "Do not output raw HTML" in content


def test_router_uses_configured_preferred_model_and_rejects_public_paid_models() -> None:
    settings = Settings(
        _env_file=None,
        openai_api_key="openai-test-key",
        gemini_api_key="gemini-test-key",
        groq_api_key="groq-test-key",
        model_priority_list=[
            ModelPriority(provider="openai", model="gpt-4o", env_key="OPENAI_API_KEY"),
            ModelPriority(provider="google", model="gemini-pro", env_key="GEMINI_API_KEY"),
            ModelPriority(provider="groq", model="groq-model", env_key="GROQ_API_KEY"),
        ],
    )
    router = ModelRouter(settings)

    configured = router._configured_models(
        role="PUBLIC",
        preferred_model="google:gemini-pro",
    )

    assert configured[0][0].model == "gemini-pro"
    with pytest.raises(ValueError, match="selected chat model"):
        router.get_llm_for_user("PUBLIC", preferred_model="openai:gpt-4o")


@pytest.mark.asyncio
async def test_owner_data_science_specialist_receives_formatting_instructions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured_prompt: list[str] = []

    class FakeAgent:
        async def ainvoke(self, state, config):
            return {
                "messages": [
                    *state["messages"],
                    AIMessage(content="- Support vector machines classify data."),
                ]
            }

    def fake_create_react_agent(_model, *, tools, prompt):
        captured_prompt.append(str(prompt.content))
        return FakeAgent()

    monkeypatch.setattr(
        "src.agents.specialists.specialist_agent.bind_agent_tools",
        lambda model, tools, settings, role, preferred_model=None: model,
    )
    monkeypatch.setattr(
        "src.agents.specialists.specialist_agent.create_react_agent",
        fake_create_react_agent,
    )
    specialist = create_specialist_node(
        "tech_data_agent",
        "Explain machine-learning concepts clearly.",
        settings=Settings(_env_file=None),
        model=object(),
    )

    task = "Compare support vector machines and neural networks in data science."
    await specialist(
        {
            "task": task,
            "messages": [HumanMessage(content=task)],
            "user_role": "OWNER",
            "allowed_tools": [],
        },
        {},
    )

    assert len(captured_prompt) == 1
    assert "clean, readable Markdown" in captured_prompt[0]
    assert "Do not output raw HTML" in captured_prompt[0]


def test_system_prompt_keeps_bhairav_identity_over_database_branding() -> None:
    message = persona_system_message(
        "Additional task instructions.",
        agent_identity={
            "agent_name": "Astra",
            "creator_name": "Example Creator",
            "agent_description": "A research assistant.",
        },
    )

    assert "You are Bhairav, created by Sujit Singh." in str(message.content)
    assert "You are Astra, created by Example Creator." not in str(message.content)
    assert "Your purpose is: A research assistant." in str(message.content)
