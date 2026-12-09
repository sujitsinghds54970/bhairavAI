import re
from typing import Annotated, Any
from uuid import UUID, uuid4

import httpx
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import StructuredTool
from langgraph.prebuilt import InjectedState

from src.agents.specialists.specialist_agent import create_specialist_node
from src.agents.state import BhairavState
from src.agents.tools.erp_tools import (
    AddDoctorInput,
    AddStaffInput,
    CreateBranchInput,
    CreateNewBranchInput,
    ErpBusinessGrowthInput,
    ErpComplianceLegalInput,
    ErpInventorySupplyChainInput,
    ErpOutletPerformanceInput,
    ErpPatientInsightsInput,
    ErpPatientRecordsInput,
    ErpStaffAttendanceInput,
    RemoveStaffInput,
    erp_get_business_growth,
    erp_get_compliance_legal,
    erp_get_inventory_supply_chain,
    erp_get_outlet_performance,
    erp_get_patient_insights,
    erp_get_patient_records,
    erp_get_staff_attendance,
)
from src.agents.tools.registry import get_tool
from src.core.config import Settings, get_settings
from src.core.logging import get_logger
from src.core.rbac import role_allows_tool
from src.services.erp_service import (
    ERP_TOKEN_EXPIRED_MESSAGE,
    ErpAccessDeniedError,
    ErpRequestError,
    ErpService,
    ErpTokenUnavailableError,
)

ERP_SYSTEM_PROMPT = (
    "You are the Vaidyavihar ERP Agent. You can READ data from all branches authorized by the "
    "connected ERP token. You can also "
    "CREATE branches, ADD/REMOVE staff, and ADD doctors. However, any WRITE operation must "
    "be confirmed by the user. Use the `create_branch`, `add_staff`, `remove_staff`, and "
    "`add_doctor` tools. Never hallucinate data. You MUST use the provided tools to fetch data. "
    "DO NOT guess or generate ERP data from your training or memory. If a tool returns an "
    "error, explain the exact returned message and what needs fixing; do not replace it with "
    "a generic permission or not-found explanation. Clearly report when the ERP token is "
    "expired or disconnected. Patient names and phone numbers are masked unless the user "
    "explicitly requests full details. If the user asks to create a branch, call "
    "`create_branch` with the exact name, city, and address provided by the user. "
    "Never invent missing branch details: ask the user for any missing required values. "
    "Branch, staff, and doctor changes, payroll updates, and inventory approvals require "
    "human approval; do not "
    "claim a write succeeded unless the approved ERP write tool confirms completion. Copy "
    "every ERP count exactly as returned; never estimate, recalculate, or substitute zero for "
    "a missing or unavailable value. Include every branch returned by the ERP. Distinguish "
    "active registered patients and registrations from daily-entry records and report-linked "
    "entries; use daily-entry metrics for questions about patient visits or reports. If a "
    "requested date range is supplied, use only that branch's requested_range metrics and "
    "state the returned start and end dates. Explain that results cover only branches "
    "authorized by the connected ERP token."
)

_FULL_DETAILS_REQUEST = re.compile(
    r"\b(full details|full names?|unmask|show (?:me )?(?:the )?patient "
    r"(?:names?|phone numbers?)|include (?:the )?names? and phone)\b",
    re.IGNORECASE,
)
_PAYROLL_WRITE_REQUEST = re.compile(
    r"\b(?:update|change|set|modify|approve)\b.{0,40}\bpayroll\b|"
    r"\bpayroll\b.{0,40}\b(?:update|change|set|modify|status)\b",
    re.IGNORECASE,
)
_INVENTORY_APPROVAL_REQUEST = re.compile(
    r"\b(?:approve|authorize|confirm)\b.{0,40}\binventory\b|"
    r"\binventory\b.{0,40}\b(?:approve|authorization|approval)\b",
    re.IGNORECASE,
)
logger = get_logger(__name__)


def _read_tools_factory(
    state: BhairavState,
    config: RunnableConfig,
    settings: Settings,
) -> list[StructuredTool]:
    configurable = config.get("configurable", {})
    redis_client = configurable.get("redis_client")
    session_factory = configurable.get("session_factory")
    tenant_value = state.get("tenant_id")
    actor_value = state.get("user_id")
    tenant_id = UUID(tenant_value) if tenant_value else None
    actor_user_id = UUID(actor_value) if actor_value else None
    role = state.get("user_role", "VIEWER")
    allowed_tools = set(state.get("allowed_tools", []))
    active_settings = settings

    async def invoke(
        read: Any,
        *,
        tenant_override: UUID | None = None,
        **kwargs: Any,
    ) -> Any:
        try:
            effective_tenant_id = tenant_override or tenant_id
            if redis_client is None or effective_tenant_id is None:
                if active_settings.mock_mode:
                    return await read(**kwargs, settings=active_settings)
                return ERP_TOKEN_EXPIRED_MESSAGE
            resolved_tenant_id = effective_tenant_id
            if role == "OWNER":
                service = ErpService(redis_client, active_settings)
                current_token = await service.get_token(resolved_tenant_id)
                if current_token is None:
                    candidate_keys = [
                        (
                            key.decode("utf-8")
                            if isinstance(key, bytes)
                            else str(key)
                        )
                        async for key in redis_client.scan_iter(match="erp:access_token:*")
                    ]
                    for candidate_key in candidate_keys:
                        candidate_text = candidate_key.removeprefix("erp:access_token:")
                        try:
                            candidate_tenant_id = UUID(candidate_text)
                        except ValueError:
                            continue
                        candidate_token = await service.get_token(candidate_tenant_id)
                        if candidate_token:
                            resolved_tenant_id = candidate_tenant_id
                            logger.info(
                                "erp_owner_tenant_fallback",
                                requested_tenant_id=str(tenant_id),
                                resolved_tenant_id=str(resolved_tenant_id),
                                key=candidate_key,
                            )
                            break
            return await read(
                **kwargs,
                redis_client=redis_client,
                tenant_id=resolved_tenant_id,
                settings=active_settings,
                session_factory=session_factory,
                actor_user_id=actor_user_id,
            )
        except ErpTokenUnavailableError as exc:
            return str(exc)
        except (ErpAccessDeniedError, ErpRequestError, httpx.HTTPError) as exc:
            return str(exc)

    tool_specs = (
        ("erp_get_patient_insights", erp_get_patient_insights, ErpPatientInsightsInput),
        (
            "erp_get_inventory_supply_chain",
            erp_get_inventory_supply_chain,
            ErpInventorySupplyChainInput,
        ),
        ("erp_get_compliance_legal", erp_get_compliance_legal, ErpComplianceLegalInput),
        ("erp_get_patient_records", erp_get_patient_records, ErpPatientRecordsInput),
        ("erp_get_business_growth", erp_get_business_growth, ErpBusinessGrowthInput),
        ("erp_get_staff_attendance", erp_get_staff_attendance, ErpStaffAttendanceInput),
        ("erp_get_outlet_performance", erp_get_outlet_performance, ErpOutletPerformanceInput),
    )
    tools: list[StructuredTool] = []
    for tool_name, read, schema in tool_specs:
        spec = get_tool(tool_name)
        if (
            tool_name not in allowed_tools
            or not role_allows_tool(role, spec.allowed_roles)
        ):
            continue

        def make_call_tool(read_fn: Any):
            async def call_tool(
                state: Annotated[dict[str, Any], InjectedState],
                **kwargs: Any,
            ) -> Any:
                injected_tenant_id: UUID | None = None
                injected_tenant_value = state.get("tenant_id")
                if isinstance(injected_tenant_value, str) and injected_tenant_value:
                    try:
                        injected_tenant_id = UUID(injected_tenant_value)
                    except ValueError:
                        injected_tenant_id = None
                logger.info(
                    "erp_tool_state_injected",
                    tenant_id=str(injected_tenant_id) if injected_tenant_id else None,
                    key=(
                        ErpService.token_key(injected_tenant_id)
                        if injected_tenant_id is not None
                        else None
                    ),
                )
                include_sensitive = kwargs.get("include_sensitive", False)
                if include_sensitive and not _FULL_DETAILS_REQUEST.search(state.get("task", "")):
                    raise PermissionError(
                        "Unmasked patient details require an explicit request in the user message."
                    )
                result = (
                    await invoke(
                        read_fn,
                        tenant_override=injected_tenant_id,
                        **kwargs,
                    )
                    if read_fn in {erp_get_patient_records, erp_get_patient_insights}
                    else await invoke(read_fn, tenant_override=injected_tenant_id)
                )
                if isinstance(result, dict) and result.get("data") == []:
                    branch_id = kwargs.get("branch_id")
                    branch_text = f" for branch {branch_id}" if branch_id else ""
                    return (
                        f"ERP API returned 0 records{branch_text}. The token scope or branch ID "
                        "might be incorrect."
                    )
                return result

            return call_tool

        description = (
            "Read patient insights from the ERP. Optionally filter by branch_id or date_range. "
            "Patient names and phone numbers are masked by default."
            if tool_name == "erp_get_patient_insights"
            else "Read ERP patient records. Patient names and phone numbers are masked by "
            "default; include_sensitive is only permitted when the user explicitly requests "
            "full patient details."
            if tool_name == "erp_get_patient_records"
            else f"Read {tool_name.removeprefix('erp_get_').replace('_', ' ')} from the live ERP."
        )
        tools.append(
            StructuredTool.from_function(
                coroutine=make_call_tool(read),
                name=tool_name,
                description=description,
                args_schema=schema,
            )
        )

    write_specs = (
        ("create_branch", CreateBranchInput, "Create a branch"),
        ("add_staff", AddStaffInput, "Add staff"),
        ("remove_staff", RemoveStaffInput, "Remove staff"),
        ("add_doctor", AddDoctorInput, "Add a doctor"),
        ("create_new_branch", CreateNewBranchInput, "Create a branch"),
    )
    for tool_name, schema, action_description in write_specs:
        spec = get_tool(tool_name)
        if tool_name not in allowed_tools or not role_allows_tool(role, spec.allowed_roles):
            continue

        def make_stage_tool(action: str):
            async def stage_write(**_kwargs: Any) -> str:
                return f"Approval required to {action.lower()}"

            return stage_write

        tools.append(
            StructuredTool.from_function(
                coroutine=make_stage_tool(action_description),
                name=tool_name,
                description=(
                    f"Stage the ERP action '{action_description}' for human approval. "
                    "Supply exact required values; never invent missing data."
                ),
                args_schema=schema,
            )
        )
    return tools


def _patient_tool_factory(
    state: BhairavState,
    config: RunnableConfig,
) -> list[StructuredTool]:
    return _read_tools_factory(state, config, get_settings())


def create_erp_agent(settings: Settings | None = None):
    active_settings = settings or get_settings()

    def read_tools_factory(
        state: BhairavState,
        config: RunnableConfig,
    ) -> list[StructuredTool]:
        return _read_tools_factory(state, config, active_settings)

    base_node = create_specialist_node(
        "erp_agent",
        ERP_SYSTEM_PROMPT,
        active_settings,
        extra_tools_factory=read_tools_factory,
    )

    async def erp_agent(
        state: BhairavState,
        config: RunnableConfig,
    ) -> dict[str, object]:
        task = state.get("task", "")
        write_tool = (
            "erp_update_payroll_status"
            if _PAYROLL_WRITE_REQUEST.search(task)
            else "erp_approve_inventory"
            if _INVENTORY_APPROVAL_REQUEST.search(task)
            else None
        )
        if write_tool is not None:
            spec = get_tool(write_tool)
            role = state.get("user_role", "VIEWER")
            if (
                not role_allows_tool(role, spec.allowed_roles)
                or write_tool not in state.get("allowed_tools", [])
            ):
                return {
                    "messages": [
                        AIMessage(
                            content="Access Denied: Your role does not permit this action."
                        )
                    ],
                    "requires_approval": False,
                }
            return {
                "pending_action": {
                    "tool_name": write_tool,
                    "__action_id": str(uuid4()),
                    "details": task,
                    "__request_body": task,
                },
                "risk_level": "high",
                "requires_approval": True,
                "next_agent": "verification_agent",
                "plan": [
                    "Prepare the requested ERP write action.",
                    "Pause for explicit human approval before any execution.",
                ],
                "audit_trail": [
                    {"event": "action_proposed", "tool": write_tool, "risk_level": "high"}
                ],
            }
        result = await base_node(state, config)
        raw_tool_results = result.get("tool_results")
        write_schemas = {
            "create_new_branch": CreateNewBranchInput,
            "create_branch": CreateBranchInput,
            "add_staff": AddStaffInput,
            "remove_staff": RemoveStaffInput,
            "add_doctor": AddDoctorInput,
        }
        for tool_result in (
            raw_tool_results if isinstance(raw_tool_results, list) else []
        ):
            if (
                not isinstance(tool_result, dict)
                or tool_result.get("tool_name") not in write_schemas
            ):
                continue
            parameters = tool_result.get("input")
            tool_name = str(tool_result["tool_name"])
            validated_input = write_schemas[tool_name].model_validate(parameters)
            action_values = validated_input.model_dump()
            tool_call_id = tool_result.get("tool_call_id")
            if not isinstance(tool_call_id, str) or not tool_call_id:
                raise ValueError("ERP write tool call is missing its execution identifier.")
            request_payload = (
                {
                    "name": action_values["branch_name"],
                    "city": action_values["city"],
                    "address": action_values["address"],
                }
                if tool_name == "create_new_branch"
                else action_values
            )
            messages = result.get("messages")
            if isinstance(messages, list):
                result = {
                    **result,
                    "messages": [
                        message
                        for message in messages
                        if not (
                            isinstance(message, ToolMessage)
                            and message.tool_call_id == tool_call_id
                        )
                    ],
                }
            return {
                **result,
                "pending_action": {
                    "tool_name": tool_name,
                    "__action_id": str(uuid4()),
                    "__tool_call_id": tool_call_id,
                    **action_values,
                    "__request_body": request_payload,
                },
                "risk_level": "high",
                "requires_approval": True,
                "next_agent": "verification_agent",
                "plan": [
                    f"Prepare the ERP {tool_name.replace('_', ' ')} request.",
                    "Pause for explicit human approval before making the ERP API call.",
                ],
                "audit_trail": [
                    {
                        "event": "action_proposed",
                        "tool": tool_name,
                        "risk_level": "high",
                        "request_payload": request_payload,
                    }
                ],
            }
        return result

    return erp_agent
