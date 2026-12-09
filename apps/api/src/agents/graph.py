from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph

from src.agents.erp_response_validation import validate_erp_response
from src.agents.models import ModelRouter
from src.agents.policies.action_policy import enforce_action_policy
from src.agents.specialists.business_ops_agent import create_business_ops_agent
from src.agents.specialists.creator_agent import create_creative_agent
from src.agents.specialists.digital_life_agent import create_digital_life_agent
from src.agents.specialists.erp_agent import create_erp_agent
from src.agents.specialists.expert_agent import create_expert_agent
from src.agents.specialists.finance_agent import create_finance_agent
from src.agents.specialists.operations_agent import create_operations_agent
from src.agents.specialists.personal_assistant import create_personal_assistant_node
from src.agents.specialists.research_agent import create_research_agent
from src.agents.specialists.tech_data_agent import create_tech_data_agent
from src.agents.specialists.verification_agent import create_verification_agent
from src.agents.state import BhairavState
from src.agents.supervisor import create_supervisor_node
from src.agents.tools.registry import execute_registered_action
from src.core.config import Settings, get_settings
from src.hitl.approval_gate import approval_gate


def build_graph(
    checkpointer: BaseCheckpointSaver[Any] | None = None,
    *,
    settings: Settings | None = None,
    supervisor_model: Any | None = None,
):
    active_settings = settings or get_settings()
    model_router = ModelRouter(active_settings)
    graph = StateGraph(BhairavState, input_schema=BhairavState)
    graph.add_node(
        "supervisor",
        create_supervisor_node(
            active_settings,
            supervisor_model,
            model_router=model_router,
        ),
    )
    graph.add_node("personal_assistant", create_personal_assistant_node(active_settings))
    graph.add_node("finance_agent", create_finance_agent(active_settings))
    graph.add_node("research_agent", create_research_agent(active_settings))
    graph.add_node("operations_agent", create_operations_agent(active_settings))
    graph.add_node("tech_data_agent", create_tech_data_agent(active_settings))
    graph.add_node("creative_agent", create_creative_agent(active_settings))
    graph.add_node("creator_agent", create_creative_agent(active_settings))
    graph.add_node("business_ops_agent", create_business_ops_agent(active_settings))
    graph.add_node("expert_agent", create_expert_agent(active_settings))
    graph.add_node("erp_agent", create_erp_agent(active_settings))
    graph.add_node("validate_erp_response", validate_erp_response)
    graph.add_node("digital_life_agent", create_digital_life_agent(active_settings))
    graph.add_node("verification_agent", create_verification_agent(active_settings))
    graph.add_node("approval", approval_gate)
    graph.add_node("execute_action", execute_registered_action)
    graph.add_node("action_policy", enforce_action_policy)

    graph.add_edge(START, "supervisor")
    graph.add_conditional_edges(
        "supervisor",
        lambda state: state.get("next_agent", "END"),
        {
            "personal_assistant": "personal_assistant",
            "finance_agent": "finance_agent",
            "research_agent": "research_agent",
            "operations_agent": "operations_agent",
            "tech_data_agent": "tech_data_agent",
            "creative_agent": "creative_agent",
            "business_ops_agent": "business_ops_agent",
            "expert_agent": "expert_agent",
            "erp_agent": "erp_agent",
            "digital_life_agent": "digital_life_agent",
            "verification": "verification_agent",
            "verification_agent": "verification_agent",
            "approval": "verification_agent",
            "END": END,
        },
    )
    for agent_name in (
        "personal_assistant",
        "finance_agent",
        "research_agent",
        "operations_agent",
        "tech_data_agent",
        "creative_agent",
        "creator_agent",
        "business_ops_agent",
        "expert_agent",
        "digital_life_agent",
    ):
        graph.add_edge(agent_name, "action_policy")
    graph.add_edge("erp_agent", "validate_erp_response")
    graph.add_conditional_edges(
        "validate_erp_response",
        lambda state: state.get("erp_validation_status", "valid"),
        {
            "valid": "action_policy",
            "retry": "erp_agent",
            "invalid": END,
        },
    )
    graph.add_edge("action_policy", "verification_agent")
    graph.add_conditional_edges(
        "verification_agent",
        lambda state: "approval" if state.get("requires_approval", False) else END,
        {"approval": "approval", END: END},
    )
    graph.add_conditional_edges(
        "approval",
        lambda state: "execute_action" if state.get("approval_decision") == "approved" else END,
        {"execute_action": "execute_action", END: END},
    )
    graph.add_edge("execute_action", END)
    return graph.compile(checkpointer=checkpointer)


def build_public_graph(
    checkpointer: BaseCheckpointSaver[Any],
    *,
    settings: Settings | None = None,
):
    active_settings = settings or get_settings()
    model_router = ModelRouter(active_settings)
    graph = StateGraph(BhairavState, input_schema=BhairavState)
    graph.add_node(
        "supervisor",
        create_supervisor_node(active_settings, model_router=model_router),
    )
    graph.add_node("personal_assistant", create_personal_assistant_node(active_settings))
    graph.add_node("research_agent", create_research_agent(active_settings))
    graph.add_node("tech_data_agent", create_tech_data_agent(active_settings))
    graph.add_node("creative_agent", create_creative_agent(active_settings))
    graph.add_edge(START, "supervisor")
    graph.add_conditional_edges(
        "supervisor",
        lambda state: state.get("next_agent", "END"),
        {
            "personal_assistant": "personal_assistant",
            "research_agent": "research_agent",
            "tech_data_agent": "tech_data_agent",
            "creative_agent": "creative_agent",
            "END": END,
        },
    )
    for agent_name in (
        "personal_assistant",
        "research_agent",
        "tech_data_agent",
        "creative_agent",
    ):
        graph.add_edge(agent_name, END)
    return graph.compile(checkpointer=checkpointer)


def build_production_graph(checkpointer: BaseCheckpointSaver[Any]):
    return build_graph(checkpointer, settings=get_settings())
