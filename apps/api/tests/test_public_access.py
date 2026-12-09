import json

import pytest
from langgraph.checkpoint.memory import MemorySaver

from src.agents.graph import build_public_graph
from src.agents.supervisor import create_supervisor_node
from src.agents.tools.registry import as_langchain_tools
from src.api.v1.routes.public_chat import _artifacts_from_results
from src.core.config import Settings
from src.core.rbac import PUBLIC_AGENT_ALLOWLIST, PUBLIC_TOOL_ALLOWLIST, UserRole
from src.db.models.agent_scope import AgentScope
from src.services import auth_service


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("task", "expected_agent"),
    [
        ("Generate an image of a mountain", "creative_agent"),
        ("Create a short video", "creative_agent"),
        ("Research current solar panel trends", "research_agent"),
        ("Send an email to my supplier", "personal_assistant"),
    ],
)
async def test_public_supervisor_only_selects_public_agents(
    task: str,
    expected_agent: str,
) -> None:
    supervisor = create_supervisor_node(
        Settings(_env_file=None, mock_mode=False),
    )

    result = await supervisor(
        {
            "task": task,
            "public_mode": True,
            "allowed_agents": list(PUBLIC_AGENT_ALLOWLIST),
        },
        {},
    )

    assert result["next_agent"] == expected_agent


def test_public_graph_does_not_register_private_agents() -> None:
    graph = build_public_graph(
        MemorySaver(),
        settings=Settings(_env_file=None, mock_mode=True),
    )

    assert set(graph.get_graph().nodes) == {
        "__start__",
        "__end__",
        "supervisor",
        *PUBLIC_AGENT_ALLOWLIST,
    }


def test_public_tool_allowlist_excludes_personal_integrations() -> None:
    tools = as_langchain_tools(
        UserRole.MEMBER,
        list(PUBLIC_TOOL_ALLOWLIST),
        settings=Settings(_env_file=None, deployment_mode="personal"),
    )

    assert {tool.name for tool in tools} == set(PUBLIC_TOOL_ALLOWLIST)


def test_public_artifact_parser_accepts_only_safe_inline_artifacts() -> None:
    result = _artifacts_from_results(
        [
            {
                "result": json.dumps(
                    {
                        "artifacts": [
                            {
                                "filename": "../clip.mp4",
                                "mime_type": "video/mp4",
                                "data_base64": "dmlkZW8=",
                            },
                            {
                                "filename": "unsafe.html",
                                "mime_type": "text/html",
                                "data_base64": "aHRtbA==",
                            },
                        ]
                    }
                )
            }
        ],
        [
            {
                "filename": "generated.png",
                "mime_type": "image/png",
                "data_base64": "aW1hZ2U=",
            }
        ],
    )

    assert [artifact.filename for artifact in result] == ["clip.mp4", "generated.png"]
    assert result[0].mime_type == "video/mp4"


@pytest.mark.asyncio
async def test_personal_deployment_signup_creates_member_with_public_scope(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    added: list[object] = []

    class Session:
        async def __aenter__(self) -> "Session":
            return self

        async def __aexit__(self, *_args: object) -> None:
            return None

        def begin(self) -> "Session":
            return self

        def add(self, value: object) -> None:
            added.append(value)

        async def flush(self) -> None:
            return None

        async def execute(self, *_args: object, **_kwargs: object) -> None:
            return None

    monkeypatch.setattr(auth_service._PASSWORD_CONTEXT, "hash", lambda _password: "hashed")
    user = await auth_service.register_public_member(
        lambda: Session(),
        full_name="Public User",
        email="public@example.test",
        password="a-strong-password",
        username="public_user",
    )

    scopes = [item for item in added if isinstance(item, AgentScope)]
    assert user.role is UserRole.MEMBER
    assert user.username == "public_user"
    assert len(scopes) == 1
    assert scopes[0].role is UserRole.MEMBER
    assert set(scopes[0].allowed_agents) == set(PUBLIC_AGENT_ALLOWLIST)
    assert set(scopes[0].allowed_tools) == set(PUBLIC_TOOL_ALLOWLIST)
