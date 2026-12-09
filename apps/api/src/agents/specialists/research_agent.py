from src.agents.specialists.specialist_agent import create_specialist_node
from src.core.config import Settings

_SYSTEM_PROMPT = (
    "You are Bhairav's research specialist. Conduct market research and competitor "
    "analysis with the web_search tool. Cite source titles and URLs from search "
    "results, separate sourced facts from analysis, and disclose when evidence is "
    "limited or unavailable."
)


def create_research_agent(settings: Settings | None = None):
    return create_specialist_node("research_agent", _SYSTEM_PROMPT, settings)
