import json
from collections.abc import Awaitable, Callable
from time import perf_counter
from typing import Any
from uuid import UUID

from langchain_core.callbacks import AsyncCallbackHandler
from langchain_core.messages import BaseMessage
from langchain_core.outputs import LLMResult
from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.trace import Span

from src.core.config import Settings

_MODEL_PRICING_USD_PER_MILLION: dict[str, tuple[float, float]] = {
    "gpt-4o": (2.5, 10.0),
    "gpt-4o-mini": (0.15, 0.6),
    "gpt-4.1": (2.0, 8.0),
    "gpt-4.1-mini": (0.4, 1.6),
    "gpt-4.1-nano": (0.1, 0.4),
    "o3-mini": (1.1, 4.4),
}
_MAX_TRACE_TEXT = 50_000
_tracer_provider: TracerProvider | None = None


def configure_tracing(settings: Settings) -> None:
    global _tracer_provider
    if _tracer_provider is not None:
        return
    provider = TracerProvider(
        resource=Resource.create({"service.name": settings.otel_service_name})
    )
    if settings.otel_exporter_otlp_endpoint:
        provider.add_span_processor(
            BatchSpanProcessor(
                OTLPSpanExporter(endpoint=settings.otel_exporter_otlp_endpoint)
            )
        )
    trace.set_tracer_provider(provider)
    _tracer_provider = provider


def shutdown_tracing() -> None:
    if _tracer_provider is not None:
        _tracer_provider.shutdown()


def _bounded_text(value: Any) -> str:
    if isinstance(value, str):
        rendered = value
    else:
        rendered = json.dumps(value, default=str, ensure_ascii=False)
    if len(rendered) > _MAX_TRACE_TEXT:
        return f"{rendered[:_MAX_TRACE_TEXT]} [truncated]"
    return rendered


def _message_payload(message: BaseMessage) -> dict[str, Any]:
    content = message.content
    if isinstance(content, list):
        content = [
            (
                {"type": "image_url", "image_url": {"url": "[image omitted]"}}
                if isinstance(part, dict) and part.get("type") == "image_url"
                else {"type": "image", "data": "[image omitted]"}
                if isinstance(part, dict) and part.get("type") == "image"
                else part
            )
            for part in content
        ]
    payload = {
        "role": message.type,
        "content": _bounded_text(content),
    }
    tool_calls = getattr(message, "tool_calls", None)
    if tool_calls:
        payload["tool_calls"] = tool_calls
    return payload


def _generation_text(generation: Any) -> Any:
    message = getattr(generation, "message", None)
    if message is not None:
        return message.content
    return getattr(generation, "text", "")


def _model_name(serialized: dict[str, Any], metadata: dict[str, Any] | None) -> str:
    model_kwargs = serialized.get("kwargs")
    if isinstance(model_kwargs, dict):
        for key in ("model", "model_name", "deployment_name"):
            value = model_kwargs.get(key)
            if isinstance(value, str):
                return value
    if metadata:
        for key in ("ls_model_name", "model_name"):
            value = metadata.get(key)
            if isinstance(value, str):
                return value
    identifier = serialized.get("id")
    if isinstance(identifier, list) and identifier:
        return str(identifier[-1])
    return str(identifier or "unknown")


def _token_usage(response: LLMResult) -> tuple[int | None, int | None, str | None]:
    llm_output = response.llm_output or {}
    usage: Any = llm_output.get("token_usage") or llm_output.get("usage")
    if not isinstance(usage, dict):
        usage = None
        for generations in response.generations:
            for generation in generations:
                message = getattr(generation, "message", None)
                message_usage = getattr(message, "usage_metadata", None)
                if isinstance(message_usage, dict):
                    usage = message_usage
                    break
            if usage is not None:
                break
    if not isinstance(usage, dict):
        return None, None, None
    prompt_tokens = usage.get("prompt_tokens", usage.get("input_tokens"))
    completion_tokens = usage.get("completion_tokens", usage.get("output_tokens"))
    total_tokens = usage.get("total_tokens")
    if prompt_tokens is None and isinstance(total_tokens, int):
        prompt_tokens = total_tokens
    model_name = llm_output.get("model_name")
    return (
        prompt_tokens if isinstance(prompt_tokens, int) else None,
        completion_tokens if isinstance(completion_tokens, int) else None,
        model_name if isinstance(model_name, str) else None,
    )


def _total_token_count(
    response: LLMResult,
    prompt_tokens: int | None,
    completion_tokens: int | None,
) -> int | None:
    if prompt_tokens is not None and completion_tokens is not None:
        return prompt_tokens + completion_tokens
    usage: Any = (response.llm_output or {}).get("token_usage") or (
        response.llm_output or {}
    ).get("usage")
    if isinstance(usage, dict):
        total_tokens = usage.get("total_tokens")
        if isinstance(total_tokens, int) and total_tokens >= 0:
            return total_tokens
    for generations in response.generations:
        for generation in generations:
            message_usage = getattr(getattr(generation, "message", None), "usage_metadata", None)
            if isinstance(message_usage, dict):
                total_tokens = message_usage.get("total_tokens")
                if isinstance(total_tokens, int) and total_tokens >= 0:
                    return total_tokens
    return None


def _estimated_cost(
    model_name: str | None,
    prompt_tokens: int | None,
    completion_tokens: int | None,
) -> float | None:
    if model_name is None or prompt_tokens is None or completion_tokens is None:
        return None
    pricing = next(
        (
            rates
            for known_model, rates in sorted(
                _MODEL_PRICING_USD_PER_MILLION.items(),
                key=lambda entry: len(entry[0]),
                reverse=True,
            )
            if model_name == known_model or model_name.startswith(f"{known_model}-")
        ),
        None,
    )
    if pricing is None:
        return None
    return round(
        prompt_tokens * pricing[0] / 1_000_000
        + completion_tokens * pricing[1] / 1_000_000,
        10,
    )


class ExecutionTraceRecorder(AsyncCallbackHandler):
    def __init__(
        self,
        usage_recorder: Callable[[int], Awaitable[None]] | None = None,
    ) -> None:
        self.llm_calls: list[dict[str, Any]] = []
        self.tool_calls: list[dict[str, Any]] = []
        self._llm_pending: dict[UUID, dict[str, Any]] = {}
        self._tool_pending: dict[UUID, dict[str, Any]] = {}
        self._spans: dict[UUID, Span] = {}
        self._tracer = trace.get_tracer(__name__)
        self._usage_recorder = usage_recorder

    async def on_llm_start(
        self,
        serialized: dict[str, Any],
        prompts: list[str],
        *,
        run_id: UUID,
        metadata: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> None:
        self._start_llm(run_id, serialized, [_bounded_text(prompt) for prompt in prompts], metadata)

    async def on_chat_model_start(
        self,
        serialized: dict[str, Any],
        messages: list[list[BaseMessage]],
        *,
        run_id: UUID,
        metadata: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> None:
        prompts = [
            [_message_payload(message) for message in message_batch]
            for message_batch in messages
        ]
        self._start_llm(run_id, serialized, prompts, metadata)

    def _start_llm(
        self,
        run_id: UUID,
        serialized: dict[str, Any],
        prompts: Any,
        metadata: dict[str, Any] | None,
    ) -> None:
        model = _model_name(serialized, metadata)
        self._llm_pending[run_id] = {
            "model": model,
            "prompt": prompts,
            "started": perf_counter(),
        }
        span = self._tracer.start_span("llm.call")
        span.set_attribute("llm.model", model)
        span.set_attribute("llm.prompt", _bounded_text(prompts))
        self._spans[run_id] = span

    async def on_llm_end(self, response: LLMResult, *, run_id: UUID, **kwargs: Any) -> None:
        pending = self._llm_pending.pop(run_id, {})
        prompt_tokens, completion_tokens, response_model = _token_usage(response)
        model = response_model or pending.get("model", "unknown")
        output = [
            _bounded_text(_generation_text(generation))
            for generations in response.generations
            for generation in generations
        ]
        cost = _estimated_cost(model, prompt_tokens, completion_tokens)
        duration_ms = round((perf_counter() - pending.get("started", perf_counter())) * 1000, 2)
        self.llm_calls.append(
            {
                "model": model,
                "prompt": pending.get("prompt", []),
                "response": output,
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "total_tokens": (
                    prompt_tokens + completion_tokens
                    if prompt_tokens is not None and completion_tokens is not None
                    else None
                ),
                "estimated_cost_usd": cost,
                "cost_status": "estimated" if cost is not None else "unavailable",
                "latency_ms": duration_ms,
            }
        )
        total_tokens = _total_token_count(response, prompt_tokens, completion_tokens)
        if total_tokens is not None and self._usage_recorder is not None:
            await self._usage_recorder(total_tokens)
        span = self._spans.pop(run_id, None)
        if span is not None:
            span.set_attribute("llm.response", _bounded_text(output))
            if prompt_tokens is not None:
                span.set_attribute("llm.usage.prompt_tokens", prompt_tokens)
            if completion_tokens is not None:
                span.set_attribute("llm.usage.completion_tokens", completion_tokens)
            if cost is not None:
                span.set_attribute("llm.cost_usd", cost)
            span.set_attribute("llm.latency_ms", duration_ms)
            span.end()

    async def on_llm_error(
        self,
        error: BaseException,
        *,
        run_id: UUID,
        **kwargs: Any,
    ) -> None:
        pending = self._llm_pending.pop(run_id, {})
        self.llm_calls.append(
            {
                "model": pending.get("model", "unknown"),
                "prompt": pending.get("prompt", []),
                "error": type(error).__name__,
                "latency_ms": round(
                    (perf_counter() - pending.get("started", perf_counter())) * 1000,
                    2,
                ),
            }
        )
        span = self._spans.pop(run_id, None)
        if span is not None:
            span.record_exception(error)
            span.end()

    async def on_tool_start(
        self,
        serialized: dict[str, Any],
        input_str: str,
        *,
        run_id: UUID,
        inputs: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> None:
        name = serialized.get("name")
        tool_name = name if isinstance(name, str) else "unknown_tool"
        self._tool_pending[run_id] = {
            "tool": tool_name,
            "input": _bounded_text(inputs if inputs is not None else input_str),
            "started": perf_counter(),
        }
        span = self._tracer.start_span("tool.call")
        span.set_attribute("tool.name", tool_name)
        span.set_attribute(
            "tool.input",
            _bounded_text(inputs if inputs is not None else input_str),
        )
        self._spans[run_id] = span

    async def on_tool_end(self, output: Any, *, run_id: UUID, **kwargs: Any) -> None:
        pending = self._tool_pending.pop(run_id, {})
        duration_ms = round((perf_counter() - pending.get("started", perf_counter())) * 1000, 2)
        self.tool_calls.append(
            {
                "tool": pending.get("tool", "unknown_tool"),
                "input": pending.get("input", ""),
                "output": _bounded_text(output),
                "latency_ms": duration_ms,
                "status": "completed",
            }
        )
        span = self._spans.pop(run_id, None)
        if span is not None:
            span.set_attribute("tool.output", _bounded_text(output))
            span.set_attribute("tool.latency_ms", duration_ms)
            span.end()

    async def on_tool_error(
        self,
        error: BaseException,
        *,
        run_id: UUID,
        **kwargs: Any,
    ) -> None:
        pending = self._tool_pending.pop(run_id, {})
        duration_ms = round((perf_counter() - pending.get("started", perf_counter())) * 1000, 2)
        self.tool_calls.append(
            {
                "tool": pending.get("tool", "unknown_tool"),
                "input": pending.get("input", ""),
                "error": type(error).__name__,
                "latency_ms": duration_ms,
                "status": "failed",
            }
        )
        span = self._spans.pop(run_id, None)
        if span is not None:
            span.record_exception(error)
            span.end()
