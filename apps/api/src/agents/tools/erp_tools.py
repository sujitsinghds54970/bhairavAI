import json
import re
from datetime import date
from typing import Any
from uuid import UUID

import httpx
from pydantic import BaseModel, ConfigDict, Field, field_validator
from redis.asyncio import Redis

from src.core.config import Settings, get_settings
from src.core.logging import get_logger
from src.services.erp_service import ErpRequestError, ErpService, ErpTokenUnavailableError

logger = get_logger(__name__)


class ErpToolInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    @field_validator("*", mode="before")
    @classmethod
    def reject_blank_strings(cls, value: Any) -> Any:
        if isinstance(value, str):
            normalized = value.strip()
            if not normalized:
                raise ValueError("ERP tool string values must not be blank.")
            return normalized
        return value


class ErpPatientInsightsInput(ErpToolInput):
    branch_id: str | None = Field(default=None, min_length=1, max_length=128)
    date_range: str | None = Field(default=None, min_length=1, max_length=100)

    @field_validator("branch_id")
    @classmethod
    def validate_branch_id(cls, value: str | None) -> str | None:
        if value is not None and not re.fullmatch(
            r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}",
            value,
        ):
            raise ValueError(
                "branch_id must contain only letters, numbers, underscores, or hyphens."
            )
        return value

    @field_validator("date_range")
    @classmethod
    def validate_date_range(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip().casefold()
        relative_ranges = {
            "today",
            "yesterday",
            "last_7_days",
            "last 7 days",
            "last_30_days",
            "last 30 days",
            "this_month",
            "this month",
            "last_month",
            "last month",
        }
        if normalized in relative_ranges:
            return value.strip()
        explicit_range = re.fullmatch(
            r"(?:from\s+)?(\d{4}-\d{2}-\d{2})\s*(?:/|\.\.|,|\bto\b)\s*"
            r"(\d{4}-\d{2}-\d{2})",
            normalized,
        )
        if explicit_range is None:
            raise ValueError(
                "date_range must be a supported relative range or two ISO dates separated "
                "by '/', '..', ',', or 'to'."
            )
        start = date.fromisoformat(explicit_range.group(1))
        end = date.fromisoformat(explicit_range.group(2))
        if start > end:
            raise ValueError("date_range start must not be after its end.")
        return value


class ErpPatientRecordsInput(ErpToolInput):
    include_sensitive: bool = False


class ErpInventorySupplyChainInput(ErpToolInput):
    pass


class ErpComplianceLegalInput(ErpToolInput):
    pass


class ErpBusinessGrowthInput(ErpToolInput):
    pass


class ErpStaffAttendanceInput(ErpToolInput):
    branch_id: int | None = Field(default=None, ge=1)
    month: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}$")
    staff_profile_id: int | None = Field(default=None, ge=1)


class ErpOutletPerformanceInput(ErpToolInput):
    pass


class CreateNewBranchInput(ErpToolInput):
    branch_name: str = Field(min_length=1, max_length=200)
    city: str = Field(min_length=1, max_length=120)
    address: str = Field(min_length=1, max_length=500)

    @field_validator("branch_name", "city", "address")
    @classmethod
    def validate_nonblank(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Branch name, city, and address must not be blank.")
        return normalized


class CreateBranchInput(ErpToolInput):
    name: str = Field(min_length=1, max_length=200)
    city: str = Field(min_length=1, max_length=120)
    address: str = Field(min_length=1, max_length=500)


class AddStaffInput(ErpToolInput):
    name: str = Field(min_length=1, max_length=200)
    role: str = Field(min_length=1, max_length=100)
    branch_id: int = Field(ge=1)
    phone: str = Field(min_length=3, max_length=32)
    email: str = Field(min_length=3, max_length=320, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class RemoveStaffInput(ErpToolInput):
    staff_id: int = Field(ge=1)


class AddDoctorInput(ErpToolInput):
    name: str = Field(min_length=1, max_length=200)
    specialization: str = Field(min_length=1, max_length=200)
    branch_id: int = Field(ge=1)


_MOCK_DATA: dict[str, list[dict[str, Any]]] = {
    "patients": [
        {
            "visit_id": "mock-visit-1",
            "name": "Aarav Sharma",
            "phone": "+919876543210",
            "visit_date": "2026-11-01",
        },
        {
            "visit_id": "mock-visit-2",
            "name": "Meera Patel",
            "phone": "+919876543211",
            "visit_date": "2026-11-01",
        },
    ],
    "staff": [
        {"staff_id": "mock-staff-1", "name": "Ravi Kumar", "shift": "morning", "status": "present"},
        {"staff_id": "mock-staff-2", "name": "Anita Shah", "shift": "morning", "status": "absent"},
        {"staff_id": "mock-staff-3", "name": "Dev Patel", "shift": "evening", "status": "present"},
        {"staff_id": "mock-staff-4", "name": "Nisha Rao", "shift": "evening", "status": "present"},
    ],
    "financials": [
        {
            "date": "2026-11-01",
            "revenue": 128000,
            "daily_patient_count": 38,
            "expenses": [{"amount": 12000, "description": "Supplies"}],
            "seven_day_average": 121000,
            "previous_week_patient_count": 45,
        }
    ],
    "outlets": [
        {"name": "Vaidyavihar Main", "revenue": 92000, "patient_count": 32, "growth_percent": 4.2},
        {"name": "Vaidyavihar West", "revenue": 36000, "patient_count": 14, "growth_percent": 1.8},
    ],
}


def _mask_phi(value: Any) -> Any:
    if isinstance(value, list):
        return [_mask_phi(item) for item in value]
    if isinstance(value, dict):
        masked: dict[str, Any] = {}
        for key, item in value.items():
            normalized = key.casefold().replace("_", "").replace("-", "")
            if normalized in {"name", "patientname", "fullname"} and isinstance(item, str):
                masked[key] = " ".join(
                    [item.split()[0][:1] + "***"] if item.split() else ["***"]
                )
            elif normalized in {"phone", "phonenumber", "mobile", "mobilephone"} and isinstance(
                item, str
            ):
                masked[key] = f"***{item[-4:]}"
            else:
                masked[key] = _mask_phi(item)
        return masked
    return value


async def _erp_get(
    endpoint: str,
    settings: Settings | None = None,
    *,
    params: dict[str, str] | None = None,
    redis_client: Redis | None = None,
    tenant_id: UUID | None = None,
    session_factory: Any | None = None,
    actor_user_id: UUID | None = None,
) -> dict[str, Any]:
    active_settings = settings or get_settings()
    if active_settings.mock_mode:
        if endpoint not in _MOCK_DATA:
            raise ErpRequestError(
                f"No mock ERP dataset is configured for the {endpoint} endpoint."
            )
        return {"source": "mock", "data": _MOCK_DATA[endpoint]}
    if redis_client is None or tenant_id is None:
        logger.info(
            "erp_tool_invoked",
            tenant_id=str(tenant_id) if tenant_id is not None else None,
            has_token=False,
        )
        raise ErpTokenUnavailableError(
            "ERP Token expired or missing. Please generate a new 1-Hour Token from the AI "
            "Control Center and update it in Bhairav's settings."
        )
    try:
        tool_token = await ErpService(redis_client, active_settings).get_token(tenant_id)
        logger.info(
            "erp_tool_invoked",
            tenant_id=str(tenant_id),
            has_token=bool(tool_token),
            key=ErpService.token_key(tenant_id),
        )
        return await ErpService(redis_client, active_settings).get(
            tenant_id,
            endpoint,
            session_factory=session_factory,
            actor_user_id=actor_user_id,
            params=params,
        )
    except ErpTokenUnavailableError:
        raise
    except (ErpRequestError, httpx.HTTPError, ValueError):
        logger.exception("erp_api_request_failed", endpoint=endpoint)
        raise


async def erp_get_patient_records(
    include_sensitive: bool = False,
    settings: Settings | None = None,
    *,
    redis_client: Redis | None = None,
    tenant_id: UUID | None = None,
    session_factory: Any | None = None,
    actor_user_id: UUID | None = None,
) -> dict[str, Any]:
    result = await _erp_get(
        "patients",
        settings,
        redis_client=redis_client,
        tenant_id=tenant_id,
        session_factory=session_factory,
        actor_user_id=actor_user_id,
    )
    if not include_sensitive and "data" in result:
        result["data"] = _mask_phi(result["data"])
    return result


async def erp_get_business_growth(
    settings: Settings | None = None,
    *,
    redis_client: Redis | None = None,
    tenant_id: UUID | None = None,
    session_factory: Any | None = None,
    actor_user_id: UUID | None = None,
) -> dict[str, Any]:
    return await _erp_get(
        "financials",
        settings,
        redis_client=redis_client,
        tenant_id=tenant_id,
        session_factory=session_factory,
        actor_user_id=actor_user_id,
    )


async def erp_get_staff_attendance(
    settings: Settings | None = None,
    *,
    branch_id: int | None = None,
    month: str | None = None,
    staff_profile_id: int | None = None,
    redis_client: Redis | None = None,
    tenant_id: UUID | None = None,
    session_factory: Any | None = None,
    actor_user_id: UUID | None = None,
) -> dict[str, Any]:
    return await _erp_get(
        "staff",
        settings,
        params={
            key: str(value)
            for key, value in {
                "branch_id": branch_id,
                "month": month,
                "staff_profile_id": staff_profile_id,
            }.items()
            if value is not None
        },
        redis_client=redis_client,
        tenant_id=tenant_id,
        session_factory=session_factory,
        actor_user_id=actor_user_id,
    )


async def erp_get_outlet_performance(
    settings: Settings | None = None,
    *,
    redis_client: Redis | None = None,
    tenant_id: UUID | None = None,
    session_factory: Any | None = None,
    actor_user_id: UUID | None = None,
) -> dict[str, Any]:
    return await _erp_get(
        "outlets",
        settings,
        redis_client=redis_client,
        tenant_id=tenant_id,
        session_factory=session_factory,
        actor_user_id=actor_user_id,
    )


async def erp_get_patient_insights(
    *,
    redis_client: Redis | None = None,
    tenant_id: UUID | None = None,
    branch_id: str | None = None,
    date_range: str | None = None,
    settings: Settings | None = None,
    session_factory: Any | None = None,
    actor_user_id: UUID | None = None,
) -> dict[str, Any]:
    result = await _erp_get(
        "patient-insights",
        settings,
        params={
            key: value
            for key, value in {
                "branch_id": branch_id,
                "date_range": date_range,
            }.items()
            if value is not None
        },
        redis_client=redis_client,
        tenant_id=tenant_id,
        session_factory=session_factory,
        actor_user_id=actor_user_id,
    )
    if "data" in result:
        result["data"] = _mask_phi(result["data"])
    return result


async def erp_create_new_branch(
    branch_name: str,
    city: str,
    address: str,
    *,
    redis_client: Redis,
    tenant_id: UUID,
    settings: Settings | None = None,
    session_factory: Any | None = None,
    actor_user_id: UUID | None = None,
) -> dict[str, Any]:
    active_settings = settings or get_settings()
    if active_settings.mock_mode:
        return {
            "source": "mock",
            "status": "simulated",
            "message": "Branch creation was simulated; no ERP data was changed.",
            "data": {"name": branch_name, "city": city, "address": address},
        }
    return await ErpService(redis_client, active_settings).create_branch(
        tenant_id,
        branch_name=branch_name,
        city=city,
        address=address,
        session_factory=session_factory,
        actor_user_id=actor_user_id,
    )


async def erp_create_branch(
    name: str,
    city: str,
    address: str,
    *,
    redis_client: Redis,
    tenant_id: UUID,
    settings: Settings | None = None,
    session_factory: Any | None = None,
    actor_user_id: UUID | None = None,
) -> dict[str, Any]:
    return await erp_create_new_branch(
        name,
        city,
        address,
        redis_client=redis_client,
        tenant_id=tenant_id,
        settings=settings,
        session_factory=session_factory,
        actor_user_id=actor_user_id,
    )


async def erp_add_staff(
    name: str,
    role: str,
    branch_id: int,
    phone: str,
    email: str,
    *,
    redis_client: Redis,
    tenant_id: UUID,
    settings: Settings | None = None,
) -> dict[str, Any]:
    active_settings = settings or get_settings()
    if active_settings.mock_mode:
        return {
            "source": "mock",
            "status": "simulated",
            "message": "Staff addition was simulated; no ERP data was changed.",
        }
    return await ErpService(redis_client, active_settings).add_staff(
        tenant_id,
        name=name,
        role=role,
        branch_id=branch_id,
        phone=phone,
        email=email,
    )


async def erp_remove_staff(
    staff_id: int,
    *,
    redis_client: Redis,
    tenant_id: UUID,
    settings: Settings | None = None,
) -> dict[str, Any]:
    active_settings = settings or get_settings()
    if active_settings.mock_mode:
        return {
            "source": "mock",
            "status": "simulated",
            "message": "Staff removal was simulated; no ERP data was changed.",
        }
    return await ErpService(redis_client, active_settings).remove_staff(
        tenant_id,
        staff_id=staff_id,
    )


async def erp_add_doctor(
    name: str,
    specialization: str,
    branch_id: int,
    *,
    redis_client: Redis,
    tenant_id: UUID,
    settings: Settings | None = None,
) -> dict[str, Any]:
    active_settings = settings or get_settings()
    if active_settings.mock_mode:
        return {
            "source": "mock",
            "status": "simulated",
            "message": "Doctor addition was simulated; no ERP data was changed.",
        }
    return await ErpService(redis_client, active_settings).add_doctor(
        tenant_id,
        name=name,
        specialization=specialization,
        branch_id=branch_id,
    )


async def erp_get_inventory_supply_chain(
    *,
    redis_client: Redis | None = None,
    tenant_id: UUID | None = None,
    settings: Settings | None = None,
    session_factory: Any | None = None,
    actor_user_id: UUID | None = None,
) -> dict[str, Any]:
    return await _erp_get(
        "inventory-supply-chain",
        settings,
        redis_client=redis_client,
        tenant_id=tenant_id,
        session_factory=session_factory,
        actor_user_id=actor_user_id,
    )


async def erp_get_compliance_legal(
    *,
    redis_client: Redis | None = None,
    tenant_id: UUID | None = None,
    settings: Settings | None = None,
    session_factory: Any | None = None,
    actor_user_id: UUID | None = None,
) -> dict[str, Any]:
    return await _erp_get(
        "compliance-legal",
        settings,
        redis_client=redis_client,
        tenant_id=tenant_id,
        session_factory=session_factory,
        actor_user_id=actor_user_id,
    )


def render_erp_result(value: dict[str, Any]) -> str:
    return json.dumps(value, ensure_ascii=True, sort_keys=True, default=str)
