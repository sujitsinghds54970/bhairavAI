from uuid import uuid4

import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.outputs import ChatGeneration, LLMResult

from src.services.observability import ExecutionTraceRecorder


@pytest.mark.asyncio
async def test_trace_recorder_captures_model_usage_cost_and_tool_latency() -> None:
    recorder = ExecutionTraceRecorder()
    llm_run_id = uuid4()
    await recorder.on_chat_model_start(
        {"kwargs": {"model": "gpt-4o-mini"}},
        [[HumanMessage(content="Calculate the margin")]],
        run_id=llm_run_id,
        metadata={},
    )
    await recorder.on_llm_end(
        LLMResult(
            generations=[[ChatGeneration(message=AIMessage(content="The margin is 20%."))]],
            llm_output={
                "model_name": "gpt-4o-mini",
                "token_usage": {"prompt_tokens": 20, "completion_tokens": 10},
            },
        ),
        run_id=llm_run_id,
    )

    tool_run_id = uuid4()
    await recorder.on_tool_start(
        {"name": "calculator"},
        '{"expression":"100 - 80"}',
        run_id=tool_run_id,
        inputs={"expression": "100 - 80"},
    )
    await recorder.on_tool_end(20, run_id=tool_run_id)

    assert recorder.llm_calls[0]["prompt_tokens"] == 20
    assert recorder.llm_calls[0]["completion_tokens"] == 10
    assert recorder.llm_calls[0]["estimated_cost_usd"] == pytest.approx(0.000009)
    assert recorder.llm_calls[0]["response"] == ["The margin is 20%."]
    assert recorder.tool_calls[0]["tool"] == "calculator"
    assert recorder.tool_calls[0]["output"] == "20"
    assert recorder.tool_calls[0]["latency_ms"] >= 0
