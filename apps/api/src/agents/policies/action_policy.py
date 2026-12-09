from dataclasses import dataclass
from enum import StrEnum

from src.agents.state import BhairavState, RiskLevel


class ActionRisk(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class ActionDisposition(StrEnum):
    AUTO_EXECUTE = "auto_execute"
    CREATE_DRAFT = "create_draft"
    REQUIRE_HUMAN_APPROVAL = "require_human_approval"


@dataclass(frozen=True)
class ActionPolicy:
    risk: ActionRisk
    disposition: ActionDisposition

    @property
    def requires_human_approval(self) -> bool:
        return self.disposition is not ActionDisposition.AUTO_EXECUTE


_POLICIES: dict[str, ActionPolicy] = {
    "erp_get_patient_insights": ActionPolicy(ActionRisk.LOW, ActionDisposition.AUTO_EXECUTE),
    "erp_get_inventory_supply_chain": ActionPolicy(ActionRisk.LOW, ActionDisposition.AUTO_EXECUTE),
    "erp_get_compliance_legal": ActionPolicy(ActionRisk.LOW, ActionDisposition.AUTO_EXECUTE),
    "erp_update_payroll_status": ActionPolicy(
        ActionRisk.HIGH,
        ActionDisposition.REQUIRE_HUMAN_APPROVAL,
    ),
    "erp_approve_inventory": ActionPolicy(
        ActionRisk.HIGH,
        ActionDisposition.REQUIRE_HUMAN_APPROVAL,
    ),
    "create_new_branch": ActionPolicy(
        ActionRisk.HIGH,
        ActionDisposition.REQUIRE_HUMAN_APPROVAL,
    ),
    "create_branch": ActionPolicy(ActionRisk.HIGH, ActionDisposition.REQUIRE_HUMAN_APPROVAL),
    "add_staff": ActionPolicy(ActionRisk.HIGH, ActionDisposition.REQUIRE_HUMAN_APPROVAL),
    "remove_staff": ActionPolicy(ActionRisk.HIGH, ActionDisposition.REQUIRE_HUMAN_APPROVAL),
    "add_doctor": ActionPolicy(ActionRisk.HIGH, ActionDisposition.REQUIRE_HUMAN_APPROVAL),
    "erp_get_patient_records": ActionPolicy(ActionRisk.LOW, ActionDisposition.AUTO_EXECUTE),
    "erp_get_business_growth": ActionPolicy(ActionRisk.LOW, ActionDisposition.AUTO_EXECUTE),
    "erp_get_staff_attendance": ActionPolicy(ActionRisk.LOW, ActionDisposition.AUTO_EXECUTE),
    "erp_get_outlet_performance": ActionPolicy(ActionRisk.LOW, ActionDisposition.AUTO_EXECUTE),
    "gmail_list_unread": ActionPolicy(ActionRisk.LOW, ActionDisposition.AUTO_EXECUTE),
    "calendar_today": ActionPolicy(ActionRisk.LOW, ActionDisposition.AUTO_EXECUTE),
    "gmail_send": ActionPolicy(ActionRisk.HIGH, ActionDisposition.REQUIRE_HUMAN_APPROVAL),
    "draft_email": ActionPolicy(ActionRisk.MEDIUM, ActionDisposition.CREATE_DRAFT),
    "calendar_create_event": ActionPolicy(
        ActionRisk.HIGH,
        ActionDisposition.REQUIRE_HUMAN_APPROVAL,
    ),
    "whatsapp_send": ActionPolicy(ActionRisk.HIGH, ActionDisposition.REQUIRE_HUMAN_APPROVAL),
    "draft_whatsapp_reply": ActionPolicy(ActionRisk.MEDIUM, ActionDisposition.CREATE_DRAFT),
    "calculator": ActionPolicy(ActionRisk.LOW, ActionDisposition.AUTO_EXECUTE),
    "web_search": ActionPolicy(ActionRisk.LOW, ActionDisposition.AUTO_EXECUTE),
    "send_email": ActionPolicy(ActionRisk.HIGH, ActionDisposition.REQUIRE_HUMAN_APPROVAL),
    "code_interpreter": ActionPolicy(ActionRisk.LOW, ActionDisposition.AUTO_EXECUTE),
    "analyze_dataset": ActionPolicy(ActionRisk.LOW, ActionDisposition.AUTO_EXECUTE),
    "image_generator": ActionPolicy(ActionRisk.LOW, ActionDisposition.AUTO_EXECUTE),
    "doc_converter": ActionPolicy(ActionRisk.LOW, ActionDisposition.AUTO_EXECUTE),
    "generate_music": ActionPolicy(ActionRisk.LOW, ActionDisposition.AUTO_EXECUTE),
    "db_query": ActionPolicy(ActionRisk.LOW, ActionDisposition.AUTO_EXECUTE),
    "create_linkedin_post": ActionPolicy(ActionRisk.MEDIUM, ActionDisposition.CREATE_DRAFT),
    "send_linkedin_message": ActionPolicy(
        ActionRisk.HIGH,
        ActionDisposition.REQUIRE_HUMAN_APPROVAL,
    ),
    "get_linkedin_feed": ActionPolicy(ActionRisk.LOW, ActionDisposition.AUTO_EXECUTE),
    "send_sms": ActionPolicy(ActionRisk.HIGH, ActionDisposition.REQUIRE_HUMAN_APPROVAL),
    "initiate_call": ActionPolicy(ActionRisk.HIGH, ActionDisposition.REQUIRE_HUMAN_APPROVAL),
    "sync_bank_transactions": ActionPolicy(ActionRisk.LOW, ActionDisposition.AUTO_EXECUTE),
    "parse_bank_email": ActionPolicy(ActionRisk.LOW, ActionDisposition.AUTO_EXECUTE),
}


def action_policy_for(tool_name: str, declared_risk: RiskLevel | None = None) -> ActionPolicy:
    try:
        policy = _POLICIES[tool_name]
    except KeyError as exc:
        raise ValueError(f"No action policy is registered for tool: {tool_name}") from exc
    if declared_risk in {"low", "medium", "high"} and declared_risk != policy.risk.value:
        raise ValueError(f"Action policy risk does not match the registry for tool: {tool_name}")
    return policy


def requires_human_approval(tool_name: str) -> bool:
    return action_policy_for(tool_name).requires_human_approval


async def enforce_action_policy(state: BhairavState) -> dict[str, object]:
    action = state.get("pending_action")
    if not isinstance(action, dict) or not action:
        return {}
    tool_name = action.get("tool_name")
    if not isinstance(tool_name, str):
        raise ValueError("Proposed action has no registered tool name.")
    from src.agents.tools.registry import get_tool

    tool = get_tool(tool_name)
    policy = action_policy_for(tool_name, tool.risk_level)
    return {
        "pending_action": {**action, "risk_level": policy.risk.value},
        "risk_level": policy.risk.value,
        "requires_approval": policy.requires_human_approval,
        "audit_trail": [
            {
                "event": "action_policy_evaluated",
                "tool": tool_name,
                "risk_level": policy.risk.value,
                "disposition": policy.disposition.value,
            }
        ],
    }
