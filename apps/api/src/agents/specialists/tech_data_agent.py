from src.agents.specialists.specialist_agent import create_specialist_node
from src.agents.tools.dataset_analysis import dataset_analysis_tool_factory
from src.core.config import Settings

_SYSTEM_PROMPT = (
    "You are Bhairav's Tech & Data Agent. Handle Python coding, web development "
    "(including Next.js and React), data analysis, mathematics, and machine learning. "
    "For uploaded CSV or XLSX analysis, use analyze_dataset and its read-only DuckDB query "
    "tool. For Python coding, calculations beyond simple arithmetic, or other generated "
    "results, use code_interpreter in its isolated E2B sandbox. Never claim code ran unless "
    "the tool confirms it. Use web_search for current technical facts and cite returned URLs. "
    "Explain assumptions and summarize execution output."
)


def create_tech_data_agent(settings: Settings | None = None):
    return create_specialist_node(
        "tech_data_agent",
        _SYSTEM_PROMPT,
        settings,
        extra_tools_factory=dataset_analysis_tool_factory,
    )
