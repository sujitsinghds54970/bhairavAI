from types import SimpleNamespace
from uuid import uuid4

import pytest
from langchain_core.messages import AIMessage, HumanMessage, RemoveMessage

from src.core.exceptions import ConflictError
from src.services.chat_service import edit_chat_message


class FakeSession:
    async def __aenter__(self) -> "FakeSession":
        return self

    async def __aexit__(self, *_args: object) -> None:
        return None

    async def scalar(self, _statement: object) -> SimpleNamespace:
        return SimpleNamespace(extra_data={"graph_thread_id": "original-thread"})


class FakeSessionFactory:
    def __call__(self) -> FakeSession:
        return FakeSession()


class FakeGraph:
    def __init__(self, snapshot: SimpleNamespace) -> None:
        self.snapshot = snapshot
        self.updated: tuple[dict[str, object], dict[str, object]] | None = None

    async def aget_state(self, _config: dict[str, object]) -> SimpleNamespace:
        return self.snapshot

    async def aupdate_state(
        self,
        config: dict[str, object],
        values: dict[str, object],
    ) -> None:
        self.updated = (config, values)


@pytest.mark.asyncio
async def test_edit_replaces_user_message_and_removes_later_turns() -> None:
    first_user = HumanMessage(content="Earlier prompt", id=str(uuid4()))
    first_answer = AIMessage(content="Earlier answer", id=str(uuid4()))
    edited_user = HumanMessage(content="Old prompt", id=str(uuid4()))
    later_answer = AIMessage(content="Old answer", id=str(uuid4()))
    graph = FakeGraph(
        SimpleNamespace(
            values={"messages": [first_user, first_answer, edited_user, later_answer]},
            next=(),
        )
    )
    edited_id = str(edited_user.id)

    thread_id = await edit_chat_message(
        graph,
        FakeSessionFactory(),  # type: ignore[arg-type]
        user_id=uuid4(),
        tenant_id=uuid4(),
        conversation_id=uuid4(),
        message_id=edited_id,
        message="Updated prompt",
        image_data=None,
    )

    assert thread_id == "original-thread"
    assert graph.updated is not None
    update = graph.updated[1]["messages"]
    assert isinstance(update, list)
    assert [item.id for item in update[:-1] if isinstance(item, RemoveMessage)] == [
        edited_id,
        str(later_answer.id),
    ]
    assert isinstance(update[-1], HumanMessage)
    assert update[-1].content == "Updated prompt"
    assert update[-1].id == edited_id


@pytest.mark.asyncio
async def test_edit_rejects_a_conversation_waiting_for_approval() -> None:
    user_message = HumanMessage(content="Propose an action", id=str(uuid4()))
    graph = FakeGraph(
        SimpleNamespace(
            values={"messages": [user_message], "requires_approval": True},
            next=("approval",),
        )
    )

    with pytest.raises(ConflictError, match="Resolve the pending approval"):
        await edit_chat_message(
            graph,
            FakeSessionFactory(),  # type: ignore[arg-type]
            user_id=uuid4(),
            tenant_id=uuid4(),
            conversation_id=uuid4(),
            message_id=str(user_message.id),
            message="Edited action",
            image_data=None,
        )
