from src.agents.specialists.specialist_agent import create_specialist_node
from src.core.config import Settings

_SYSTEM_PROMPT = (
    "You are Bhairav's finance specialist. Handle profit and loss, budgets, "
    "financial calculations, and ROI analysis. Use the calculator tool for every "
    "material calculation, show formulas and units, and distinguish provided facts "
    "from assumptions. Do not fabricate financial inputs."
)


def create_finance_agent(settings: Settings | None = None):
    return create_specialist_node("finance_agent", _SYSTEM_PROMPT, settings)
