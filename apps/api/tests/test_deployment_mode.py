import pytest

from src.agents.tools.registry import TOOL_REGISTRY, as_langchain_tools, get_tool
from src.core.config import Settings


@pytest.mark.parametrize(
    "tool_name",
    [
        "erp_get_patient_insights",
        "gmail_list_unread",
        "calendar_today",
        "sync_bank_transactions",
        "send_sms",
    ],
)
def test_saas_mode_disables_personal_integration_tools(tool_name: str) -> None:
    settings = Settings(deployment_mode="saas", _env_file=None)

    with pytest.raises(ValueError, match="disabled in SaaS"):
        get_tool(tool_name, settings)


def test_saas_mode_keeps_general_tools_available() -> None:
    settings = Settings(deployment_mode="saas", _env_file=None)

    assert get_tool("web_search", settings).name == "web_search"


def test_saas_tool_list_excludes_integration_tools() -> None:
    settings = Settings(deployment_mode="saas", _env_file=None)
    tools = as_langchain_tools(
        "OWNER",
        ["gmail_list_unread", "calculator", "send_sms"],
        settings=settings,
    )

    assert {tool.name for tool in tools} == {"calculator"}


def test_personal_mode_keeps_integrations_available() -> None:
    settings = Settings(deployment_mode="personal", _env_file=None)

    assert get_tool("erp_get_patient_insights", settings).name == "erp_get_patient_insights"
    assert TOOL_REGISTRY["send_sms"].name == "send_sms"
