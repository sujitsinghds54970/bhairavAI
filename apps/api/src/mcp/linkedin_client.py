import json
import os
from typing import Any

from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client
from src.core.config import Settings, get_settings


async def call_linkedin_tool(
    tool_name: str,
    arguments: dict[str, str] | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    active_settings = settings or get_settings()
    if active_settings.mock_mode:
        return {
            "source": "mock",
            "tool": tool_name,
            "result": "LinkedIn MCP action simulated; no LinkedIn request was sent.",
        }
    if not active_settings.linkedin_mcp_command:
        raise RuntimeError(
            "LinkedIn MCP is not configured. Set LINKEDIN_MCP_COMMAND and LINKEDIN_MCP_ARGS."
        )
    try:
        raw_args = json.loads(active_settings.linkedin_mcp_args)
    except json.JSONDecodeError as exc:
        raise RuntimeError("LINKEDIN_MCP_ARGS must be a JSON array of strings.") from exc
    if not isinstance(raw_args, list) or not all(isinstance(arg, str) for arg in raw_args):
        raise RuntimeError("LINKEDIN_MCP_ARGS must be a JSON array of strings.")

    environment = {
        key: value
        for key in ("HOME", "PATH")
        if (value := os.environ.get(key))
    }
    if active_settings.linkedin_mcp_access_token:
        environment["LINKEDIN_ACCESS_TOKEN"] = active_settings.linkedin_mcp_access_token
    server = StdioServerParameters(
        command=active_settings.linkedin_mcp_command,
        args=raw_args,
        env=environment or None,
    )
    async with stdio_client(server) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()
            result = await session.call_tool(tool_name, arguments=arguments or {})
    if result.isError:
        raise RuntimeError(f"LinkedIn MCP tool '{tool_name}' returned an error.")
    content = [
        item.model_dump(mode="json")
        for item in result.content
        if hasattr(item, "model_dump")
    ]
    return {"source": "live", "tool": tool_name, "content": content}


async def create_linkedin_post(text: str, settings: Settings | None = None) -> dict[str, Any]:
    return await call_linkedin_tool("create_linkedin_post", {"text": text}, settings)


async def send_linkedin_message(
    profile_url: str,
    text: str,
    settings: Settings | None = None,
) -> dict[str, Any]:
    return await call_linkedin_tool(
        "send_linkedin_message",
        {"profile_url": profile_url, "text": text},
        settings,
    )


async def get_linkedin_feed(settings: Settings | None = None) -> dict[str, Any]:
    return await call_linkedin_tool("get_linkedin_feed", settings=settings)
