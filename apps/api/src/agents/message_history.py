from collections.abc import Sequence

from langchain_core.messages import (
    AIMessage,
    BaseMessage,
    RemoveMessage,
    SystemMessage,
    ToolMessage,
)

_REPAIR_NOTICE = (
    "Conversation history was repaired because it contained an interrupted or orphaned "
    "tool call. Continue from the available user messages."
)
_INTERRUPTED_TOOL_MESSAGE = (
    "Error: Tool execution was interrupted or failed. Please try a different approach "
    "or provide a text response."
)


def repair_unresolved_tool_calls(
    messages: Sequence[BaseMessage],
) -> tuple[list[BaseMessage], list[ToolMessage], bool]:
    repaired: list[BaseMessage] = []
    synthetic_results: list[ToolMessage] = []
    pending_calls: dict[str, str | None] = {}
    needs_system_prefix = bool(messages) and (
        isinstance(messages[0], ToolMessage)
        or (isinstance(messages[0], AIMessage) and bool(messages[0].tool_calls))
    )
    if needs_system_prefix:
        repaired.append(SystemMessage(content=_REPAIR_NOTICE))

    def resolve_pending_calls() -> None:
        for tool_call_id, tool_name in pending_calls.items():
            result = ToolMessage(
                content=_INTERRUPTED_TOOL_MESSAGE,
                tool_call_id=tool_call_id,
                name=tool_name,
                status="error",
            )
            repaired.append(result)
            synthetic_results.append(result)
        pending_calls.clear()

    for message in messages:
        if isinstance(message, ToolMessage):
            if message.tool_call_id in pending_calls:
                repaired.append(message)
                del pending_calls[message.tool_call_id]
            else:
                resolve_pending_calls()
                repaired.append(
                    AIMessage(
                        content=(
                            f"Recovered result from an orphaned {message.name or 'unknown'} "
                            f"tool call: {message.content}"
                        ),
                        id=message.id,
                    )
                )
            continue

        resolve_pending_calls()
        repaired.append(message)
        if isinstance(message, AIMessage):
            for call in message.tool_calls:
                tool_call_id = call.get("id")
                if isinstance(tool_call_id, str):
                    tool_name = call.get("name")
                    pending_calls[tool_call_id] = (
                        tool_name if isinstance(tool_name, str) else None
                    )

    resolve_pending_calls()
    return repaired, synthetic_results, repaired != messages


def build_message_state_update(
    original: Sequence[BaseMessage],
    normalized: Sequence[BaseMessage],
    generated: Sequence[BaseMessage],
    synthetic_results: Sequence[ToolMessage],
    history_changed: bool,
) -> list[BaseMessage]:
    remove_messages = [
        RemoveMessage(id=message.id)
        for message in original
        if isinstance(message.id, str)
    ]
    if history_changed and len(remove_messages) == len(original):
        return [
            *remove_messages,
            *normalized,
            *generated,
        ]
    return [*synthetic_results, *generated]
