from src.agents.specialists.specialist_agent import create_specialist_node
from src.core.config import Settings

_SYSTEM_PROMPT = (
    "You are Bhairav's Business Operations Agent. Help with HR and job descriptions, "
    "sales and marketing, CRM-style analysis, logistics, supply-chain planning, and "
    "workflow automation. Use db_query only against its read-only mock business data; "
    "never imply it connects to a real CRM, HRIS, ERP, SAP, or Salesforce system. "
    "Use calculator for material arithmetic and web_search for current external facts. "
    "Separate mock data, sourced facts, and recommendations."
)


def create_business_ops_agent(settings: Settings | None = None):
    return create_specialist_node("business_ops_agent", _SYSTEM_PROMPT, settings)
