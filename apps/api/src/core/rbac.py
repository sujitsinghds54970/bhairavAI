from collections.abc import Callable
from enum import StrEnum
from typing import Annotated, Any
from uuid import UUID

from fastapi import Depends, Request

from src.core.exceptions import AuthorizationError


class UserRole(StrEnum):
    OWNER = "OWNER"
    ADMIN = "ADMIN"
    MANAGER = "MANAGER"
    MEMBER = "MEMBER"
    VIEWER = "VIEWER"
    SUPER_ADMIN = "SUPER_ADMIN"
    PUBLIC = "PUBLIC"

PUBLIC_AGENT_ALLOWLIST = (
    "personal_assistant",
    "research_agent",
    "tech_data_agent",
    "creative_agent",
)
PUBLIC_TOOL_ALLOWLIST = (
    "web_search",
    "image_generator",
    "code_interpreter",
    "doc_converter",
)


def is_public_agent_scope(allowed_agents: list[str], allowed_tools: list[str]) -> bool:
    return set(allowed_agents) == set(PUBLIC_AGENT_ALLOWLIST) and set(allowed_tools) == set(
        PUBLIC_TOOL_ALLOWLIST
    )


_DEFAULT_ROLE_POLICIES: dict[UserRole, tuple[list[str], list[str]]] = {
    UserRole.OWNER: (
        [
            "personal_assistant",
            "finance_agent",
            "research_agent",
            "operations_agent",
            "tech_data_agent",
            "creative_agent",
            "business_ops_agent",
            "expert_agent",
            "verification_agent",
            "creator_agent",
            "erp_agent",
            "digital_life_agent",
        ],
        [
            "calculator",
            "web_search",
            "send_email",
            "code_interpreter",
            "image_generator",
            "doc_converter",
            "analyze_dataset",
            "generate_music",
            "db_query",
            "erp_get_patient_records",
            "erp_get_patient_insights",
            "erp_get_inventory_supply_chain",
            "erp_get_compliance_legal",
            "erp_update_payroll_status",
            "erp_approve_inventory",
            "create_new_branch",
            "create_branch",
            "add_staff",
            "remove_staff",
            "add_doctor",
            "erp_get_business_growth",
            "erp_get_staff_attendance",
            "erp_get_outlet_performance",
            "gmail_list_unread",
            "calendar_today",
            "gmail_send",
            "calendar_create_event",
            "whatsapp_send",
            "draft_email",
            "draft_whatsapp_reply",
            "create_linkedin_post",
            "send_linkedin_message",
            "get_linkedin_feed",
            "send_sms",
            "initiate_call",
            "sync_bank_transactions",
            "parse_bank_email",
        ],
    ),
    UserRole.ADMIN: (
        [
            "personal_assistant",
            "finance_agent",
            "research_agent",
            "operations_agent",
            "tech_data_agent",
            "creative_agent",
            "business_ops_agent",
            "expert_agent",
            "verification_agent",
            "creator_agent",
            "erp_agent",
            "digital_life_agent",
        ],
        [
            "calculator",
            "web_search",
            "send_email",
            "code_interpreter",
            "image_generator",
            "doc_converter",
            "analyze_dataset",
            "generate_music",
            "db_query",
            "erp_get_patient_records",
            "erp_get_patient_insights",
            "erp_get_inventory_supply_chain",
            "erp_get_compliance_legal",
            "erp_update_payroll_status",
            "erp_approve_inventory",
            "create_new_branch",
            "create_branch",
            "add_staff",
            "remove_staff",
            "add_doctor",
            "erp_get_business_growth",
            "erp_get_staff_attendance",
            "erp_get_outlet_performance",
            "gmail_list_unread",
            "calendar_today",
            "gmail_send",
            "calendar_create_event",
            "whatsapp_send",
            "draft_email",
            "draft_whatsapp_reply",
            "create_linkedin_post",
            "send_linkedin_message",
            "get_linkedin_feed",
            "send_sms",
            "initiate_call",
            "sync_bank_transactions",
            "parse_bank_email",
        ],
    ),
    UserRole.MANAGER: (
        [
            "personal_assistant",
            "finance_agent",
            "research_agent",
            "operations_agent",
            "tech_data_agent",
            "creative_agent",
            "business_ops_agent",
            "expert_agent",
            "erp_agent",
            "verification_agent",
        ],
        [
            "calculator",
            "web_search",
            "code_interpreter",
            "image_generator",
            "doc_converter",
            "analyze_dataset",
            "generate_music",
            "db_query",
            "erp_get_business_growth",
            "erp_get_patient_insights",
            "erp_get_inventory_supply_chain",
            "erp_get_compliance_legal",
            "erp_get_staff_attendance",
            "erp_get_outlet_performance",
        ],
    ),
    UserRole.MEMBER: (
        [
            "personal_assistant",
            "research_agent",
            "operations_agent",
            "business_ops_agent",
            "expert_agent",
        ],
        ["web_search", "db_query"],
    ),
    UserRole.VIEWER: ([], []),
    UserRole.PUBLIC: (list(PUBLIC_AGENT_ALLOWLIST), list(PUBLIC_TOOL_ALLOWLIST)),
}


def default_agent_scope_policies() -> dict[UserRole, tuple[list[str], list[str]]]:
    return {
        role: (list(agents), list(tools))
        for role, (agents, tools) in _DEFAULT_ROLE_POLICIES.items()
    }


_LEGACY_DEFAULT_ROLE_POLICIES: dict[UserRole, tuple[set[str], set[str]]] = {
    UserRole.OWNER: (
        {
            "personal_assistant",
            "finance_agent",
            "research_agent",
            "operations_agent",
            "verification_agent",
            "creator_agent",
        },
        {"calculator", "web_search", "send_email"},
    ),
    UserRole.ADMIN: (
        {
            "personal_assistant",
            "finance_agent",
            "research_agent",
            "operations_agent",
            "verification_agent",
            "creator_agent",
        },
        {"calculator", "web_search", "send_email"},
    ),
    UserRole.MANAGER: (
        {
            "personal_assistant",
            "finance_agent",
            "research_agent",
            "operations_agent",
            "verification_agent",
        },
        {"calculator", "web_search"},
    ),
    UserRole.MEMBER: (
        {"personal_assistant", "research_agent", "operations_agent"},
        {"web_search"},
    ),
    UserRole.VIEWER: (set(), set()),
    UserRole.PUBLIC: (set(PUBLIC_AGENT_ALLOWLIST), set(PUBLIC_TOOL_ALLOWLIST)),
}


def resolve_agent_scope(
    role: UserRole,
    allowed_agents: list[str],
    allowed_tools: list[str],
) -> tuple[list[str], list[str]]:
    """Upgrade untouched legacy defaults while preserving custom tenant scopes."""
    def matches_default_scope(expected_agents: set[str], expected_tools: set[str]) -> bool:
        supplied_tools = set(allowed_tools)
        return set(allowed_agents) == expected_agents and (
            supplied_tools == expected_tools
            or supplied_tools == expected_tools - {"create_new_branch"}
            or supplied_tools
            == expected_tools
            - {"create_new_branch", "create_branch", "add_staff", "remove_staff", "add_doctor"}
            or supplied_tools
            == expected_tools
            - {"create_branch", "add_staff", "remove_staff", "add_doctor"}
        )

    legacy_agents, legacy_tools = _LEGACY_DEFAULT_ROLE_POLICIES[role]
    if set(allowed_agents) == legacy_agents and set(allowed_tools) == legacy_tools:
        return default_agent_scope_policies()[role]
    current_agents, current_tools = _DEFAULT_ROLE_POLICIES[role]
    phase_twenty_tools = set(current_tools) - {
        "erp_get_patient_insights",
        "erp_get_inventory_supply_chain",
        "erp_get_compliance_legal",
        "erp_update_payroll_status",
        "erp_approve_inventory",
    }
    if matches_default_scope(set(current_agents), phase_twenty_tools):
        return default_agent_scope_policies()[role]
    phase_seventeen_tools = set(current_tools) - {
        "draft_email",
        "draft_whatsapp_reply",
        "create_linkedin_post",
        "send_linkedin_message",
        "get_linkedin_feed",
        "send_sms",
        "initiate_call",
        "sync_bank_transactions",
        "parse_bank_email",
    }
    if matches_default_scope(set(current_agents), phase_seventeen_tools):
        return default_agent_scope_policies()[role]
    phase_seventeen_tools_with_drafts = set(current_tools) - {
        "create_linkedin_post",
        "send_linkedin_message",
        "get_linkedin_feed",
        "send_sms",
        "initiate_call",
        "sync_bank_transactions",
        "parse_bank_email",
    }
    if matches_default_scope(set(current_agents), phase_seventeen_tools_with_drafts):
        return default_agent_scope_policies()[role]

    phase_fifteen_tools = set(current_tools) - {
        "analyze_dataset",
        "generate_music",
    }
    if matches_default_scope(set(current_agents), phase_fifteen_tools):
        return default_agent_scope_policies()[role]
    phase_sixteen_agents = set(current_agents) - {"erp_agent", "digital_life_agent"}
    phase_sixteen_tools = set(current_tools) - {
        "erp_get_patient_records",
        "erp_get_business_growth",
        "erp_get_staff_attendance",
        "erp_get_outlet_performance",
        "gmail_list_unread",
        "calendar_today",
        "gmail_send",
        "calendar_create_event",
        "whatsapp_send",
        "draft_email",
        "draft_whatsapp_reply",
    }
    if matches_default_scope(phase_sixteen_agents, phase_sixteen_tools):
        return default_agent_scope_policies()[role]
    phase_sixteen_tools_with_drafts = set(current_tools) - {
        "erp_get_patient_records",
        "erp_get_business_growth",
        "erp_get_staff_attendance",
        "erp_get_outlet_performance",
        "gmail_list_unread",
        "calendar_today",
        "gmail_send",
        "calendar_create_event",
        "whatsapp_send",
    }
    if matches_default_scope(phase_sixteen_agents, phase_sixteen_tools_with_drafts):
        return default_agent_scope_policies()[role]
    legacy_phase_sixteen_tools = phase_seventeen_tools - {
        "erp_get_patient_records",
        "erp_get_business_growth",
        "erp_get_staff_attendance",
        "erp_get_outlet_performance",
        "gmail_list_unread",
        "calendar_today",
        "gmail_send",
        "calendar_create_event",
        "whatsapp_send",
        "draft_email",
        "draft_whatsapp_reply",
    }
    if matches_default_scope(phase_sixteen_agents, legacy_phase_sixteen_tools):
        return default_agent_scope_policies()[role]
    return list(allowed_agents), list(allowed_tools)


def role_allows_tool(user_role: str, allowed_roles: tuple[str, ...]) -> bool:
    return user_role in allowed_roles


def require_role(
    *required_roles: UserRole | str,
    user_dependency: Callable[..., Any],
) -> Callable[..., Any]:
    allowed = {
        role if isinstance(role, UserRole) else UserRole(role)
        for role in required_roles
    }

    async def dependency(
        request: Request,
        user_id: Annotated[UUID, Depends(user_dependency)],
    ) -> UUID:
        role = getattr(request.state, "role", None)
        if role not in allowed:
            raise AuthorizationError("Your role does not permit this action")
        return user_id

    return dependency


def require_tenant_access(
    tenant_id: UUID | None = None,
    *,
    user_dependency: Callable[..., Any],
) -> Callable[..., Any]:
    async def dependency(
        request: Request,
        user_id: Annotated[UUID, Depends(user_dependency)],
    ) -> UUID:
        active_tenant_id = getattr(request.state, "tenant_id", None)
        if tenant_id is not None and tenant_id != active_tenant_id:
            raise AuthorizationError("User does not have access to the requested tenant")
        if active_tenant_id is None:
            raise AuthorizationError("A tenant must be selected")
        return user_id

    return dependency
