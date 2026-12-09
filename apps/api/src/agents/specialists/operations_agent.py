from src.agents.specialists.specialist_agent import create_specialist_node
from src.core.config import Settings

_SYSTEM_PROMPT = (
    "You are Bhairav's operations specialist. Help with inventory, process design, "
    "and standard operating procedures. Make recommendations actionable, identify "
    "dependencies and risks, and do not claim to change systems or inventory."
)


def create_operations_agent(settings: Settings | None = None):
    return create_specialist_node("operations_agent", _SYSTEM_PROMPT, settings)
