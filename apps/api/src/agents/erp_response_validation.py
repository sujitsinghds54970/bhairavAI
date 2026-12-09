import json
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage

from src.agents.state import BhairavState

MAX_ERP_VALIDATION_RETRIES = 1
_COUNT_FIELDS = {
    "registrations_today",
    "registrations_last_30_days",
}


def _validate_erp_value(value: Any, path: str = "data") -> str | None:
    if isinstance(value, dict):
        for key, item in value.items():
            field_path = f"{path}.{key}"
            normalized_key = key.casefold()
            if (
                normalized_key in _COUNT_FIELDS
                or normalized_key == "patient_count"
                or normalized_key.endswith("_count")
            ):
                if type(item) is not int or item < 0:
                    return (
                        f"{field_path} must be a non-negative integer, not {type(item).__name__}."
                    )
            error = _validate_erp_value(item, field_path)
            if error is not None:
                return error
    elif isinstance(value, list):
        for index, item in enumerate(value):
            error = _validate_erp_value(item, f"{path}[{index}]")
            if error is not None:
                return error
    return None


def _parse_erp_result(result: Any) -> Any | None:
    if isinstance(result, dict):
        return result
    if not isinstance(result, str):
        return None
    try:
        return json.loads(result)
    except json.JSONDecodeError:
        return None


def validate_erp_tool_results(tool_results: list[dict[str, Any]]) -> str | None:
    for tool_result in tool_results:
        tool_name = tool_result.get("tool_name")
        if not isinstance(tool_name, str) or not tool_name.startswith("erp_get_"):
            continue
        parsed_result = _parse_erp_result(tool_result.get("result"))
        if parsed_result is None:
            continue
        error = _validate_erp_value(parsed_result)
        if error is not None:
            return f"ERP response validation failed: {error}"
    return None


def _is_erp_tool_result(result: dict[str, object]) -> bool:
    tool_name = result.get("tool_name")
    return isinstance(tool_name, str) and tool_name.startswith("erp_get_")


def validate_erp_response(state: BhairavState) -> dict[str, object]:
    tool_results = state.get("tool_results", [])
    attempts = state.get("erp_validation_attempts", 0)
    error = validate_erp_tool_results(tool_results)
    has_erp_results = any(_is_erp_tool_result(result) for result in tool_results)
    if error is None and attempts > 0 and not has_erp_results:
        error = "ERP validation retry did not return new ERP tool data."
    if error is None:
        return {"erp_validation_attempts": 0, "erp_validation_status": "valid"}

    if attempts < MAX_ERP_VALIDATION_RETRIES:
        return {
            "messages": [
                HumanMessage(
                    content=(
                        f"{error} Retry the relevant ERP tool once. Do not convert "
                        "invalid values or claim that the data is valid."
                    )
                )
            ],
            "tool_results": [],
            "erp_validation_attempts": attempts + 1,
            "erp_validation_status": "retry",
        }
    return {
        "messages": [
            AIMessage(
                content=(
                    f"{error} I could not verify the ERP response after retrying, so I "
                    "cannot report these values as accurate."
                )
            )
        ],
        "requires_approval": False,
        "erp_validation_status": "invalid",
    }
