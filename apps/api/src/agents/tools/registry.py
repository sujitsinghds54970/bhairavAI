import json
import re
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal
from urllib.parse import urlparse
from uuid import UUID

import httpx
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import StructuredTool
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy.ext.asyncio import async_sessionmaker

from src.agents.policies.action_policy import (
    ActionDisposition,
    action_policy_for,
)
from src.agents.state import BhairavState, RiskLevel
from src.agents.tools.calculator import calculator
from src.agents.tools.code_interpreter import execute_python
from src.agents.tools.dataset_analysis import AnalyzeDatasetInput, analyze_dataset
from src.agents.tools.doc_converter import convert_markdown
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
    erp_add_doctor,
    erp_add_staff,
    erp_create_branch,
    erp_create_new_branch,
    erp_get_business_growth,
    erp_get_compliance_legal,
    erp_get_inventory_supply_chain,
    erp_get_outlet_performance,
    erp_get_patient_insights,
    erp_get_patient_records,
    erp_get_staff_attendance,
    erp_remove_staff,
)
from src.agents.tools.finance_tools import parse_bank_email, sync_bank_transactions
from src.agents.tools.google_tools import (
    create_calendar_event,
    get_unread_emails,
    get_upcoming_events,
    send_google_email,
    send_whatsapp_message,
)
from src.agents.tools.image_generator import generate_image
from src.agents.tools.music_generator import generate_music
from src.agents.tools.twilio_tools import initiate_call, send_sms
from src.agents.tools.web_search import web_search
from src.core.config import Settings, get_settings
from src.core.logging import get_logger
from src.core.rbac import role_allows_tool
from src.mcp.linkedin_client import (
    create_linkedin_post,
    get_linkedin_feed,
    send_linkedin_message,
)
from src.services.erp_service import (
    ErpAccessDeniedError,
    ErpRequestError,
    ErpTokenUnavailableError,
)
from src.services.notification_service import store_tool_audit_event

logger = get_logger(__name__)
_ERP_WRITE_TOOLS = {
    "create_new_branch",
    "create_branch",
    "add_staff",
    "remove_staff",
    "add_doctor",
}


class WebSearchInput(BaseModel):
    query: str = Field(min_length=1, max_length=1000)


class CalculatorInput(BaseModel):
    expression: str = Field(min_length=1, max_length=300)


class SendEmailInput(BaseModel):
    recipient: str = Field(min_length=3, max_length=320)
    subject: str = Field(min_length=1, max_length=300)
    body: str = Field(min_length=1, max_length=20_000)


class DraftEmailInput(BaseModel):
    recipient: str | None = Field(default=None, min_length=3, max_length=320)
    subject: str = Field(min_length=1, max_length=300)
    body: str = Field(min_length=1, max_length=20_000)


class CodeInterpreterInput(BaseModel):
    code: str = Field(min_length=1, max_length=20_000)


class ImageGeneratorInput(BaseModel):
    prompt: str = Field(min_length=1, max_length=4_000)


class DocConverterInput(BaseModel):
    markdown_content: str = Field(min_length=1, max_length=100_000)
    output_format: Literal["docx", "pptx", "pdf"]


class GenerateMusicInput(BaseModel):
    prompt: str = Field(min_length=1, max_length=2_000)
    duration: int = Field(ge=1, le=30)


class DbQueryInput(BaseModel):
    sql: str = Field(min_length=1, max_length=5_000)


class ErpWriteActionInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    details: str = Field(min_length=1, max_length=4_000)


class EmptyToolInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CalendarEventInput(BaseModel):
    summary: str = Field(min_length=1, max_length=300)
    start: str = Field(min_length=1, max_length=80)
    end: str = Field(min_length=1, max_length=80)


class WhatsAppSendInput(BaseModel):
    phone: str = Field(min_length=5, max_length=32)
    text: str = Field(min_length=1, max_length=4_000)

    @field_validator("phone")
    @classmethod
    def validate_phone(cls, value: str) -> str:
        normalized = value.removeprefix("+")
        if not normalized.isdigit():
            raise ValueError("WhatsApp recipient must be an international phone number.")
        return value


class DraftWhatsAppReplyInput(BaseModel):
    phone: str = Field(min_length=5, max_length=32)
    text: str = Field(min_length=1, max_length=4_000)


class LinkedInPostInput(BaseModel):
    text: str = Field(min_length=1, max_length=3_000)


class LinkedInMessageInput(BaseModel):
    profile_url: str = Field(min_length=10, max_length=2_000)
    text: str = Field(min_length=1, max_length=4_000)

    @field_validator("profile_url")
    @classmethod
    def validate_profile_url(cls, value: str) -> str:
        parsed = urlparse(value)
        if (
            parsed.scheme != "https"
            or parsed.hostname not in {"linkedin.com", "www.linkedin.com"}
            or not parsed.path.startswith("/in/")
        ):
            raise ValueError("LinkedIn messages require an https://linkedin.com/in/ profile URL.")
        return value


class ParseBankEmailInput(BaseModel):
    email_body: str = Field(min_length=1, max_length=50_000)


class SendSmsInput(BaseModel):
    to: str = Field(min_length=7, max_length=32)
    body: str = Field(min_length=1, max_length=1_600)

    @field_validator("to")
    @classmethod
    def validate_phone(cls, value: str) -> str:
        if not re.fullmatch(r"\+[1-9]\d{6,14}", value):
            raise ValueError("SMS recipient must be an international E.164 phone number.")
        return value


class InitiateCallInput(BaseModel):
    to: str = Field(min_length=7, max_length=32)
    script: str = Field(min_length=1, max_length=4_000)

    @field_validator("to")
    @classmethod
    def validate_phone(cls, value: str) -> str:
        if not re.fullmatch(r"\+[1-9]\d{6,14}", value):
            raise ValueError("Call recipient must be an international E.164 phone number.")
        return value


async def _erp_patients_tool(include_sensitive: bool = False) -> dict[str, Any]:
    return await erp_get_patient_records(include_sensitive)


async def _erp_growth_tool() -> dict[str, Any]:
    return await erp_get_business_growth()


async def _erp_staff_tool(
    branch_id: int | None = None,
    month: str | None = None,
    staff_profile_id: int | None = None,
) -> dict[str, Any]:
    return await erp_get_staff_attendance(
        branch_id=branch_id,
        month=month,
        staff_profile_id=staff_profile_id,
    )


async def _erp_outlets_tool() -> dict[str, Any]:
    return await erp_get_outlet_performance()


async def _erp_patient_insights_tool() -> dict[str, Any]:
    return await erp_get_patient_insights()


async def _erp_inventory_tool() -> dict[str, Any]:
    return await erp_get_inventory_supply_chain()


async def _erp_compliance_tool() -> dict[str, Any]:
    return await erp_get_compliance_legal()


async def _erp_approved_write_action(details: str) -> dict[str, str]:
    return {
        "status": "approved_not_executed",
        "message": (
            "Human approval was recorded, but no ERP write endpoint is configured. "
            "No ERP data was changed."
        ),
        "details": details,
    }


async def _gmail_unread_tool() -> dict[str, Any]:
    return await get_unread_emails()


async def _calendar_today_tool() -> dict[str, Any]:
    return await get_upcoming_events()


async def _gmail_send_tool(recipient: str, subject: str, body: str) -> dict[str, Any]:
    return await send_google_email(recipient, subject, body)


async def _draft_email_tool(
    recipient: str | None,
    subject: str,
    body: str,
) -> dict[str, Any]:
    return {
        "status": "drafted",
        "recipient": recipient,
        "subject": subject,
        "body": body,
        "message": "Draft stored in the pending approval record; no email was sent.",
    }


async def _calendar_create_tool(summary: str, start: str, end: str) -> dict[str, Any]:
    return await create_calendar_event(summary, start, end)


async def _whatsapp_send_tool(phone: str, text: str) -> dict[str, Any]:
    return await send_whatsapp_message(phone, text)


async def _draft_whatsapp_reply_tool(phone: str, text: str) -> dict[str, Any]:
    return {
        "status": "drafted",
        "phone": phone,
        "text": text,
        "message": "Draft stored in the pending approval record; no message was sent.",
    }


async def _linkedin_post_tool(text: str) -> dict[str, Any]:
    return await create_linkedin_post(text)


async def _linkedin_message_tool(profile_url: str, text: str) -> dict[str, Any]:
    return await send_linkedin_message(profile_url, text)


async def _linkedin_feed_tool() -> dict[str, Any]:
    return await get_linkedin_feed()


async def _send_sms_tool(to: str, body: str) -> dict[str, Any]:
    return await send_sms(to, body)


async def _initiate_call_tool(to: str, script: str) -> dict[str, Any]:
    return await initiate_call(to, script)


async def _sync_bank_transactions_tool() -> dict[str, Any]:
    return await sync_bank_transactions()


@dataclass(frozen=True)
class ToolSpec:
    name: str
    function: Callable[..., Any]
    risk_level: RiskLevel
    required_scope: str
    allowed_roles: tuple[str, ...]
    input_schema: type[BaseModel]


async def send_email(
    recipient: str,
    subject: str,
    body: str,
    settings: Settings | None = None,
) -> dict[str, str | bool]:
    active_settings = settings or get_settings()
    if active_settings.mock_mode:
        return {
            "status": "simulated",
            "recipient": recipient,
            "subject": subject,
            "sent": False,
        }
    raise NotImplementedError("A live email delivery provider has not been configured.")


async def _web_search_tool(query: str) -> str:
    return await web_search(query)


async def _calculator_tool(expression: str) -> float:
    return calculator(expression)


async def _send_email_tool(recipient: str, subject: str, body: str) -> dict[str, str | bool]:
    return await send_email(recipient, subject, body)


async def _code_interpreter_tool(code: str) -> str:
    return await execute_python(code)


async def _image_generator_tool(prompt: str) -> dict[str, str]:
    return await generate_image(prompt)


async def _doc_converter_tool(
    markdown_content: str,
    output_format: Literal["docx", "pptx", "pdf"],
) -> dict[str, str]:
    return await convert_markdown(markdown_content, output_format)


async def _generate_music_tool(prompt: str, duration: int) -> dict[str, str]:
    return await generate_music(prompt, duration)


_MOCK_BUSINESS_SCHEMA = """
CREATE TABLE sales (
    sale_id INTEGER PRIMARY KEY,
    region TEXT NOT NULL,
    product TEXT NOT NULL,
    amount REAL NOT NULL,
    quarter TEXT NOT NULL
);
CREATE TABLE employees (
    employee_id INTEGER PRIMARY KEY,
    department TEXT NOT NULL,
    role TEXT NOT NULL,
    location TEXT NOT NULL,
    status TEXT NOT NULL
);
CREATE TABLE inventory (
    product TEXT PRIMARY KEY,
    units INTEGER NOT NULL,
    reorder_level INTEGER NOT NULL
);
"""
_MOCK_BUSINESS_DATA = """
INSERT INTO sales VALUES
    (1, 'North', 'Widget A', 12500.0, 'Q1'),
    (2, 'South', 'Widget B', 9800.0, 'Q1'),
    (3, 'North', 'Widget B', 14300.0, 'Q2'),
    (4, 'West', 'Widget A', 11200.0, 'Q2');
INSERT INTO employees VALUES
    (1, 'Sales', 'Account Executive', 'North', 'active'),
    (2, 'People', 'Recruiter', 'South', 'active'),
    (3, 'Operations', 'Planner', 'West', 'active');
INSERT INTO inventory VALUES
    ('Widget A', 42, 30),
    ('Widget B', 18, 25);
"""
_FORBIDDEN_SQL = re.compile(r";|--|/\*|\*/")
_SQLITE_WRITE_ACTIONS = {
    sqlite3.SQLITE_INSERT,
    sqlite3.SQLITE_UPDATE,
    sqlite3.SQLITE_DELETE,
    sqlite3.SQLITE_CREATE_INDEX,
    sqlite3.SQLITE_CREATE_TABLE,
    sqlite3.SQLITE_CREATE_TEMP_INDEX,
    sqlite3.SQLITE_CREATE_TEMP_TABLE,
    sqlite3.SQLITE_CREATE_TEMP_TRIGGER,
    sqlite3.SQLITE_CREATE_TEMP_VIEW,
    sqlite3.SQLITE_CREATE_TRIGGER,
    sqlite3.SQLITE_CREATE_VIEW,
    sqlite3.SQLITE_DROP_INDEX,
    sqlite3.SQLITE_DROP_TABLE,
    sqlite3.SQLITE_DROP_TEMP_INDEX,
    sqlite3.SQLITE_DROP_TEMP_TABLE,
    sqlite3.SQLITE_DROP_TEMP_TRIGGER,
    sqlite3.SQLITE_DROP_TEMP_VIEW,
    sqlite3.SQLITE_DROP_TRIGGER,
    sqlite3.SQLITE_DROP_VIEW,
    sqlite3.SQLITE_ALTER_TABLE,
    sqlite3.SQLITE_ATTACH,
    sqlite3.SQLITE_DETACH,
}


def _mock_business_query(sql: str) -> str:
    query = sql.strip()
    if not query or len(query) > 5_000 or _FORBIDDEN_SQL.search(query):
        raise ValueError("Provide one read-only SELECT query of at most 5,000 characters.")
    if not re.match(r"^(?:select|with)\b", query, re.IGNORECASE):
        raise ValueError("Only SELECT queries are allowed.")

    connection = sqlite3.connect(":memory:")
    try:
        connection.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 1_000_000)
        connection.setlimit(sqlite3.SQLITE_LIMIT_SQL_LENGTH, 5_000)
        connection.setlimit(sqlite3.SQLITE_LIMIT_COLUMN, 100)
        connection.setlimit(sqlite3.SQLITE_LIMIT_COMPOUND_SELECT, 20)
        connection.executescript(_MOCK_BUSINESS_SCHEMA + _MOCK_BUSINESS_DATA)
        connection.execute("PRAGMA query_only = ON")

        def authorize(
            action: int,
            arg1: str | None,
            arg2: str | None,
            *_: str | None,
        ) -> int:
            if action in _SQLITE_WRITE_ACTIONS or action == sqlite3.SQLITE_PRAGMA:
                return sqlite3.SQLITE_DENY
            if action == sqlite3.SQLITE_FUNCTION and (arg2 or arg1 or "").casefold() == (
                "load_extension"
            ):
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        connection.set_authorizer(authorize)
        connection.set_progress_handler(lambda: 1, 100_000)
        cursor = connection.execute(query)
        if cursor.description is None:
            raise ValueError("Only read-only SELECT queries are allowed.")
        columns = [column[0] for column in cursor.description]
        rows = cursor.fetchmany(101)
        if len(rows) > 100:
            raise ValueError("Queries may return no more than 100 rows.")
        return json.dumps(
            {"columns": columns, "rows": [list(row) for row in rows]},
            ensure_ascii=True,
            default=str,
        )
    except sqlite3.Error as exc:
        raise ValueError(f"Mock business query failed: {exc}") from exc
    finally:
        connection.close()


async def _db_query_tool(sql: str) -> str:
    return _mock_business_query(sql)


TOOL_REGISTRY: dict[str, ToolSpec] = {
    "erp_get_patient_insights": ToolSpec(
        name="erp_get_patient_insights",
        function=_erp_patient_insights_tool,
        risk_level="low",
        required_scope="erp:patients:read",
        allowed_roles=("OWNER", "ADMIN"),
        input_schema=ErpPatientInsightsInput,
    ),
    "erp_get_inventory_supply_chain": ToolSpec(
        name="erp_get_inventory_supply_chain",
        function=_erp_inventory_tool,
        risk_level="low",
        required_scope="erp:inventory:read",
        allowed_roles=("OWNER", "ADMIN", "MANAGER"),
        input_schema=ErpInventorySupplyChainInput,
    ),
    "erp_get_compliance_legal": ToolSpec(
        name="erp_get_compliance_legal",
        function=_erp_compliance_tool,
        risk_level="low",
        required_scope="erp:compliance:read",
        allowed_roles=("OWNER", "ADMIN", "MANAGER"),
        input_schema=ErpComplianceLegalInput,
    ),
    "erp_update_payroll_status": ToolSpec(
        name="erp_update_payroll_status",
        function=_erp_approved_write_action,
        risk_level="high",
        required_scope="erp:payroll:write",
        allowed_roles=("OWNER", "ADMIN"),
        input_schema=ErpWriteActionInput,
    ),
    "erp_approve_inventory": ToolSpec(
        name="erp_approve_inventory",
        function=_erp_approved_write_action,
        risk_level="high",
        required_scope="erp:inventory:approve",
        allowed_roles=("OWNER", "ADMIN"),
        input_schema=ErpWriteActionInput,
    ),
    "create_new_branch": ToolSpec(
        name="create_new_branch",
        function=erp_create_new_branch,
        risk_level="high",
        required_scope="erp:branches:write",
        allowed_roles=("OWNER", "ADMIN"),
        input_schema=CreateNewBranchInput,
    ),
    "create_branch": ToolSpec(
        name="create_branch",
        function=erp_create_branch,
        risk_level="high",
        required_scope="erp:branches:write",
        allowed_roles=("OWNER", "ADMIN"),
        input_schema=CreateBranchInput,
    ),
    "add_staff": ToolSpec(
        name="add_staff",
        function=erp_add_staff,
        risk_level="high",
        required_scope="erp:staff:write",
        allowed_roles=("OWNER", "ADMIN"),
        input_schema=AddStaffInput,
    ),
    "remove_staff": ToolSpec(
        name="remove_staff",
        function=erp_remove_staff,
        risk_level="high",
        required_scope="erp:staff:write",
        allowed_roles=("OWNER", "ADMIN"),
        input_schema=RemoveStaffInput,
    ),
    "add_doctor": ToolSpec(
        name="add_doctor",
        function=erp_add_doctor,
        risk_level="high",
        required_scope="erp:doctors:write",
        allowed_roles=("OWNER", "ADMIN"),
        input_schema=AddDoctorInput,
    ),
    "erp_get_patient_records": ToolSpec(
        name="erp_get_patient_records",
        function=_erp_patients_tool,
        risk_level="low",
        required_scope="erp:patients:read",
        allowed_roles=("OWNER", "ADMIN"),
        input_schema=ErpPatientRecordsInput,
    ),
    "erp_get_business_growth": ToolSpec(
        name="erp_get_business_growth",
        function=_erp_growth_tool,
        risk_level="low",
        required_scope="erp:financials:read",
        allowed_roles=("OWNER", "ADMIN", "MANAGER"),
        input_schema=ErpBusinessGrowthInput,
    ),
    "erp_get_staff_attendance": ToolSpec(
        name="erp_get_staff_attendance",
        function=_erp_staff_tool,
        risk_level="low",
        required_scope="erp:staff:read",
        allowed_roles=("OWNER", "ADMIN", "MANAGER"),
        input_schema=ErpStaffAttendanceInput,
    ),
    "erp_get_outlet_performance": ToolSpec(
        name="erp_get_outlet_performance",
        function=_erp_outlets_tool,
        risk_level="low",
        required_scope="erp:outlets:read",
        allowed_roles=("OWNER", "ADMIN", "MANAGER"),
        input_schema=ErpOutletPerformanceInput,
    ),
    "gmail_list_unread": ToolSpec(
        name="gmail_list_unread",
        function=_gmail_unread_tool,
        risk_level="low",
        required_scope="google:gmail:read",
        allowed_roles=("OWNER", "ADMIN", "MANAGER"),
        input_schema=EmptyToolInput,
    ),
    "calendar_today": ToolSpec(
        name="calendar_today",
        function=_calendar_today_tool,
        risk_level="low",
        required_scope="google:calendar:read",
        allowed_roles=("OWNER", "ADMIN", "MANAGER"),
        input_schema=EmptyToolInput,
    ),
    "gmail_send": ToolSpec(
        name="gmail_send",
        function=_gmail_send_tool,
        risk_level="high",
        required_scope="google:gmail:send",
        allowed_roles=("OWNER", "ADMIN"),
        input_schema=SendEmailInput,
    ),
    "draft_email": ToolSpec(
        name="draft_email",
        function=_draft_email_tool,
        risk_level="medium",
        required_scope="google:gmail:draft",
        allowed_roles=("OWNER", "ADMIN"),
        input_schema=DraftEmailInput,
    ),
    "calendar_create_event": ToolSpec(
        name="calendar_create_event",
        function=_calendar_create_tool,
        risk_level="high",
        required_scope="google:calendar:write",
        allowed_roles=("OWNER", "ADMIN"),
        input_schema=CalendarEventInput,
    ),
    "whatsapp_send": ToolSpec(
        name="whatsapp_send",
        function=_whatsapp_send_tool,
        risk_level="high",
        required_scope="whatsapp:send",
        allowed_roles=("OWNER", "ADMIN"),
        input_schema=WhatsAppSendInput,
    ),
    "draft_whatsapp_reply": ToolSpec(
        name="draft_whatsapp_reply",
        function=_draft_whatsapp_reply_tool,
        risk_level="medium",
        required_scope="whatsapp:draft",
        allowed_roles=("OWNER", "ADMIN"),
        input_schema=DraftWhatsAppReplyInput,
    ),
    "create_linkedin_post": ToolSpec(
        name="create_linkedin_post",
        function=_linkedin_post_tool,
        risk_level="medium",
        required_scope="linkedin:post",
        allowed_roles=("OWNER", "ADMIN"),
        input_schema=LinkedInPostInput,
    ),
    "send_linkedin_message": ToolSpec(
        name="send_linkedin_message",
        function=_linkedin_message_tool,
        risk_level="high",
        required_scope="linkedin:message",
        allowed_roles=("OWNER", "ADMIN"),
        input_schema=LinkedInMessageInput,
    ),
    "get_linkedin_feed": ToolSpec(
        name="get_linkedin_feed",
        function=_linkedin_feed_tool,
        risk_level="low",
        required_scope="linkedin:read",
        allowed_roles=("OWNER", "ADMIN"),
        input_schema=EmptyToolInput,
    ),
    "send_sms": ToolSpec(
        name="send_sms",
        function=_send_sms_tool,
        risk_level="high",
        required_scope="twilio:sms:send",
        allowed_roles=("OWNER", "ADMIN"),
        input_schema=SendSmsInput,
    ),
    "initiate_call": ToolSpec(
        name="initiate_call",
        function=_initiate_call_tool,
        risk_level="high",
        required_scope="twilio:voice:call",
        allowed_roles=("OWNER", "ADMIN"),
        input_schema=InitiateCallInput,
    ),
    "sync_bank_transactions": ToolSpec(
        name="sync_bank_transactions",
        function=_sync_bank_transactions_tool,
        risk_level="low",
        required_scope="finance:transactions:read",
        allowed_roles=("OWNER", "ADMIN"),
        input_schema=EmptyToolInput,
    ),
    "parse_bank_email": ToolSpec(
        name="parse_bank_email",
        function=parse_bank_email,
        risk_level="low",
        required_scope="finance:alerts:read",
        allowed_roles=("OWNER", "ADMIN"),
        input_schema=ParseBankEmailInput,
    ),
    "calculator": ToolSpec(
        name="calculator",
        function=_calculator_tool,
        risk_level="low",
        required_scope="finance:calculate",
        allowed_roles=("OWNER", "ADMIN", "MANAGER"),
        input_schema=CalculatorInput,
    ),
    "web_search": ToolSpec(
        name="web_search",
        function=_web_search_tool,
        risk_level="low",
        required_scope="research:read",
        allowed_roles=("OWNER", "ADMIN", "MANAGER", "MEMBER", "PUBLIC"),
        input_schema=WebSearchInput,
    ),
    "send_email": ToolSpec(
        name="send_email",
        function=_send_email_tool,
        risk_level="high",
        required_scope="email:send",
        allowed_roles=("OWNER", "ADMIN"),
        input_schema=SendEmailInput,
    ),
    "code_interpreter": ToolSpec(
        name="code_interpreter",
        function=_code_interpreter_tool,
        risk_level="moderate",
        required_scope="code:execute",
        allowed_roles=("OWNER", "ADMIN", "MANAGER", "MEMBER", "PUBLIC"),
        input_schema=CodeInterpreterInput,
    ),
    "analyze_dataset": ToolSpec(
        name="analyze_dataset",
        function=analyze_dataset,
        risk_level="moderate",
        required_scope="data:analyze",
        allowed_roles=("OWNER", "ADMIN", "MANAGER"),
        input_schema=AnalyzeDatasetInput,
    ),
    "image_generator": ToolSpec(
        name="image_generator",
        function=_image_generator_tool,
        risk_level="low",
        required_scope="creative:generate",
        allowed_roles=("OWNER", "ADMIN", "MANAGER", "MEMBER", "PUBLIC"),
        input_schema=ImageGeneratorInput,
    ),
    "doc_converter": ToolSpec(
        name="doc_converter",
        function=_doc_converter_tool,
        risk_level="low",
        required_scope="creative:generate",
        allowed_roles=("OWNER", "ADMIN", "MANAGER", "MEMBER", "PUBLIC"),
        input_schema=DocConverterInput,
    ),
    "generate_music": ToolSpec(
        name="generate_music",
        function=_generate_music_tool,
        risk_level="low",
        required_scope="creative:generate",
        allowed_roles=("OWNER", "ADMIN", "MANAGER"),
        input_schema=GenerateMusicInput,
    ),
    "db_query": ToolSpec(
        name="db_query",
        function=_db_query_tool,
        risk_level="low",
        required_scope="business:read",
        allowed_roles=("OWNER", "ADMIN", "MANAGER", "MEMBER"),
        input_schema=DbQueryInput,
    ),
}


def get_tool(name: str, settings: Settings | None = None) -> ToolSpec:
    try:
        spec = TOOL_REGISTRY[name]
    except KeyError as exc:
        raise ValueError(f"Unknown tool: {name}") from exc
    if not _tool_enabled(spec, settings or get_settings()):
        raise ValueError(f"Tool '{name}' is disabled in SaaS deployments")
    return spec


def _tool_enabled(spec: ToolSpec, settings: Settings) -> bool:
    if settings.deployment_mode == "personal":
        return True
    name = spec.name
    return not (
        name.startswith("erp_")
        or name in {
            "create_new_branch",
            "create_branch",
            "add_staff",
            "remove_staff",
            "add_doctor",
        }
        or name.startswith(("gmail_", "calendar_", "whatsapp_"))
        or name in {"draft_email", "draft_whatsapp_reply"}
        or name in {"sync_bank_transactions", "parse_bank_email"}
        or name in {"send_sms", "initiate_call"}
    )


def as_langchain_tools(
    user_role: str,
    allowed_tools: list[str],
    settings: Settings | None = None,
) -> list[StructuredTool]:
    active_settings = settings or get_settings()

    def create_safe_runner(spec: ToolSpec) -> Callable[..., Any]:
        async def invoke_safely(config: RunnableConfig, **kwargs: Any) -> Any:
            try:
                policy = action_policy_for(spec.name, spec.risk_level)
                if policy.requires_human_approval:
                    raise PermissionError(
                        f"Tool '{spec.name}' requires the human approval workflow."
                    )
                if spec.name == "image_generator":
                    configurable = config.get("configurable", {})
                    redis_client = configurable.get("redis_client")
                    return await generate_image(
                        **kwargs,
                        settings=active_settings,
                        public_user=configurable.get("public_mode") is True,
                        public_pro=configurable.get("public_pro") is True,
                        allow_public_paid_models=(
                            configurable.get("allow_public_paid_models") is True
                        ),
                        redis_client=redis_client,
                        rate_limit_key=str(
                            configurable.get("public_rate_limit_key", "")
                        ),
                    )
                return await spec.function(**kwargs)
            except Exception as exc:
                logger.exception(
                    "agent_tool_execution_failed",
                    tool=spec.name,
                    error_type=type(exc).__name__,
                )
                return json.dumps(
                    {
                        "error": f"{type(exc).__name__}: {str(exc)[:1_000]}",
                        "tool": spec.name,
                    },
                    ensure_ascii=True,
                )

        return invoke_safely

    return [
        StructuredTool.from_function(
            coroutine=create_safe_runner(spec),
            name=spec.name,
            description=f"Tool requiring scope '{spec.required_scope}' ({spec.risk_level} risk).",
            args_schema=spec.input_schema,
        )
        for spec in TOOL_REGISTRY.values()
        if (
            _tool_enabled(spec, active_settings)
            and
            user_role in spec.allowed_roles
            and spec.name in allowed_tools
            and not spec.name.startswith("erp_")
            and action_policy_for(spec.name, spec.risk_level).disposition
            is ActionDisposition.AUTO_EXECUTE
            and spec.name != "analyze_dataset"
        )
    ]


async def execute_registered_action(
    state: BhairavState,
    config: RunnableConfig,
) -> dict[str, object]:
    if state.get("approval_decision") != "approved":
        raise PermissionError("Consequential actions require an approved decision.")
    action = state.get("pending_action")
    if not isinstance(action, dict):
        raise ValueError("There is no pending action to execute.")
    tool_name = action.get("tool_name")
    if not isinstance(tool_name, str):
        raise ValueError("Pending action has no registered tool name.")

    configured_settings = config.get("configurable", {}).get("settings")
    spec = get_tool(
        tool_name,
        configured_settings if isinstance(configured_settings, Settings) else None,
    )
    if (
        not role_allows_tool(state.get("user_role", "VIEWER"), spec.allowed_roles)
        or tool_name not in state.get("allowed_tools", [])
    ):
        return {
            "requires_approval": False,
            "approval_decision": "rejected",
            "messages": [
                AIMessage(content="Access Denied: Your role does not permit this action.")
            ],
            "audit_trail": [
                {
                    "event": "tool_access_denied",
                    "tool": tool_name,
                    "role": state.get("user_role", "UNKNOWN"),
                }
            ],
        }
    if not action_policy_for(tool_name, spec.risk_level).requires_human_approval:
        raise ValueError("Only actions requiring human approval may use this execution path.")
    parameters = {
        key: value
        for key, value in action.items()
        if key not in {"tool_name", "risk_level"} and not key.startswith("__")
    }
    validated = spec.input_schema.model_validate(parameters)
    configurable = config.get("configurable", {})
    session_factory = configurable.get("session_factory")
    if not isinstance(session_factory, async_sessionmaker):
        raise RuntimeError("Approved tool execution requires an audit session factory.")
    try:
        tenant_id = UUID(str(configurable["tenant_id"]))
        actor_user_id = UUID(str(configurable["actor_user_id"]))
        conversation_id = UUID(str(configurable["conversation_id"]))
    except (KeyError, ValueError) as exc:
        raise RuntimeError("Approved tool execution is missing audit identity context.") from exc
    await store_tool_audit_event(
        session_factory,
        tenant_id=tenant_id,
        actor_user_id=actor_user_id,
        conversation_id=conversation_id,
        agent="execute_action",
        tool=tool_name,
        event_type="tool_execution_requested",
    )
    try:
        if tool_name in _ERP_WRITE_TOOLS:
            redis_client = configurable.get("redis_client")
            if redis_client is None:
                raise RuntimeError("Approved ERP writes require the Redis credential store.")
            write_context: dict[str, Any] = {
                "redis_client": redis_client,
                "tenant_id": tenant_id,
                "settings": (
                    configured_settings
                    if isinstance(configured_settings, Settings)
                    else get_settings()
                ),
            }
            if tool_name in {"create_new_branch", "create_branch"}:
                write_context.update(
                    session_factory=session_factory,
                    actor_user_id=actor_user_id,
                )
            result = await spec.function(
                **validated.model_dump(),
                **write_context,
            )
        else:
            result = await spec.function(**validated.model_dump())
    except (
        ErpAccessDeniedError,
        ErpRequestError,
        ErpTokenUnavailableError,
        httpx.HTTPError,
    ) as exc:
        message = str(exc)
        await store_tool_audit_event(
            session_factory,
            tenant_id=tenant_id,
            actor_user_id=actor_user_id,
            conversation_id=conversation_id,
            agent="execute_action",
            tool=tool_name,
            event_type="tool_execution_completed",
            details={"status": "failed", "error": message[:1_000]},
        )
        messages: list[AIMessage | ToolMessage] = []
        if tool_name in _ERP_WRITE_TOOLS:
            tool_call_id = action.get("__tool_call_id")
            if not isinstance(tool_call_id, str) or not tool_call_id:
                raise RuntimeError(
                    "Approved branch action is missing its tool call identifier."
                ) from exc
            messages.append(
                ToolMessage(
                    content=message,
                    tool_call_id=tool_call_id,
                    name=tool_name,
                    status="error",
                )
            )
        messages.append(AIMessage(content=message))
        return {
            "tool_results": [
                {"tool_name": tool_name, "result": message, "risk_level": spec.risk_level}
            ],
            "messages": messages,
            "audit_trail": [
                {
                    "event": "tool_execution_failed",
                    "tool": tool_name,
                    "error": message,
                    "approved_action": True,
                }
            ],
        }
    except Exception:
        await store_tool_audit_event(
            session_factory,
            tenant_id=tenant_id,
            actor_user_id=actor_user_id,
            conversation_id=conversation_id,
            agent="execute_action",
            tool=tool_name,
            event_type="tool_execution_completed",
            details={"status": "failed"},
        )
        raise
    audit_details: dict[str, Any] = {"status": "completed"}
    if tool_name == "whatsapp_send":
        phone = str(validated.model_dump().get("phone", ""))
        audit_details.update(
            {
                "phone": f"***{phone[-4:]}",
                "text": str(validated.model_dump().get("text", ""))[:4_000],
            }
        )
    await store_tool_audit_event(
        session_factory,
        tenant_id=tenant_id,
        actor_user_id=actor_user_id,
        conversation_id=conversation_id,
        agent="execute_action",
        tool=tool_name,
        event_type="tool_execution_completed",
        details=audit_details,
    )
    completion_message = json.dumps(
        {"action": tool_name, "status": "completed", "result": result},
        sort_keys=True,
        default=str,
    )
    messages: list[AIMessage | ToolMessage] = []
    if tool_name in _ERP_WRITE_TOOLS:
        tool_call_id = action.get("__tool_call_id")
        if not isinstance(tool_call_id, str) or not tool_call_id:
            raise RuntimeError("Approved branch action is missing its tool call identifier.")
        messages.append(
            ToolMessage(
                content=json.dumps(result, sort_keys=True, default=str),
                tool_call_id=tool_call_id,
                name=tool_name,
            )
        )
    messages.append(AIMessage(content=completion_message))
    return {
        "tool_results": [{"tool_name": tool_name, "result": result, "risk_level": spec.risk_level}],
        "messages": messages,
        "audit_trail": [
            {
                "event": "tool_execution_completed",
                "tool": tool_name,
                "input": parameters,
                "result": result,
                "approved_action": True,
            }
        ],
    }
