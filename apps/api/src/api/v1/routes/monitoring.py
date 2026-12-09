import asyncio
from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from redis.asyncio import Redis
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from src.agents.tools.erp_tools import (
    erp_get_business_growth,
    erp_get_patient_records,
    erp_get_staff_attendance,
)
from src.agents.tools.google_tools import get_unread_emails, get_upcoming_events
from src.api.dependencies import get_current_tenant, get_current_user, require_role
from src.core.tenant_context import current_tenant_id
from src.db.models.notification import MonitoringConfig, Notification
from src.services.notification_service import (
    list_notifications,
    mark_notification_read,
    set_monitor_enabled,
)

router = APIRouter(dependencies=[Depends(get_current_tenant)])
AuthenticatedUser = Annotated[UUID, Depends(get_current_user)]
AdminUser = Annotated[UUID, Depends(require_role("OWNER", "ADMIN"))]


class MonitorToggle(BaseModel):
    enabled: bool


class NotificationRead(BaseModel):
    id: UUID
    category: str
    severity: str
    title: str
    message: str
    details: dict[str, object]
    read_at: datetime | None
    created_at: datetime


class NotificationReadResponse(BaseModel):
    notifications: list[NotificationRead]


@router.get("/overview")
async def get_monitor_overview(request: Request, _user: AuthenticatedUser) -> dict[str, object]:
    tenant_id: UUID = request.state.tenant_id
    factory: async_sessionmaker = request.app.state.session_factory
    context_token = current_tenant_id.set(tenant_id)
    try:
        async with factory() as session:
            config = await session.scalar(
                select(MonitoringConfig).where(MonitoringConfig.tenant_id == tenant_id)
            )
            pending_whatsapp = await session.scalar(
                select(func.count(Notification.id)).where(
                    Notification.tenant_id == tenant_id,
                    Notification.category == "whatsapp_inbound",
                    Notification.read_at.is_(None),
                )
            )
    finally:
        current_tenant_id.reset(context_token)
    patients, staff, financials, emails, events = await _overview_sources(
        redis_client=request.app.state.redis,
        tenant_id=tenant_id,
        session_factory=factory,
        actor_user_id=_user,
    )
    patient_rows = _as_list(patients.get("data"))
    staff_rows = _as_list(staff.get("data"))
    finance_rows = _as_list(financials.get("data"))
    financial_data = finance_rows[0] if finance_rows else {}
    patient_count = int(financial_data.get("daily_patient_count", len(patient_rows)))
    return {
        "monitor_enabled": bool(config and config.enabled),
        "can_toggle": request.state.role.value in {"OWNER", "ADMIN"},
        "last_cycle_at": (
            config.last_cycle_at.isoformat()
            if config and config.last_cycle_at
            else None
        ),
        "erp": {
            "source": patients.get("source"),
            "revenue": financial_data.get("revenue"),
            "patient_count": patient_count,
            "staff_present": sum(row.get("status") == "present" for row in staff_rows),
            "staff_total": len(staff_rows),
        },
        "inbox": {
            "source": emails.get("source"),
            "unread_count": emails.get("unread_count", len(emails.get("emails", []))),
        },
        "calendar": {
            "source": events.get("source"),
            "today_count": len(events.get("events", [])),
            "events": events.get("events", []),
        },
        "whatsapp_pending": int(pending_whatsapp or 0),
    }


@router.put("/enabled")
async def put_monitor_enabled(
    body: MonitorToggle,
    request: Request,
    _user: AdminUser,
) -> dict[str, bool]:
    config = await set_monitor_enabled(
        request.app.state.session_factory,
        tenant_id=request.state.tenant_id,
        enabled=body.enabled,
    )
    return {"enabled": config.enabled}


@router.get("/notifications", response_model=NotificationReadResponse)
async def get_monitor_notifications(
    request: Request,
    _user: AuthenticatedUser,
) -> NotificationReadResponse:
    notifications = await list_notifications(
        request.app.state.session_factory,
        tenant_id=request.state.tenant_id,
    )
    return NotificationReadResponse(
        notifications=[
            NotificationRead(
                id=item.id,
                category=item.category,
                severity=item.severity,
                title=item.title,
                message=item.message,
                details=item.details,
                read_at=item.read_at,
                created_at=item.created_at,
            )
            for item in notifications
        ]
    )


@router.put("/notifications/{notification_id}/read")
async def put_notification_read(
    notification_id: UUID,
    request: Request,
    _user: AuthenticatedUser,
) -> dict[str, bool]:
    updated = await mark_notification_read(
        request.app.state.session_factory,
        tenant_id=request.state.tenant_id,
        notification_id=notification_id,
    )
    if not updated:
        raise HTTPException(status_code=404, detail="Notification not found.")
    return {"read": True}


async def _overview_sources(
    *,
    redis_client: Redis,
    tenant_id: UUID,
    session_factory: async_sessionmaker,
    actor_user_id: UUID,
) -> tuple[dict, dict, dict, dict, dict]:
    return await asyncio.gather(
        erp_get_patient_records(
            redis_client=redis_client,
            tenant_id=tenant_id,
            session_factory=session_factory,
            actor_user_id=actor_user_id,
        ),
        erp_get_staff_attendance(
            redis_client=redis_client,
            tenant_id=tenant_id,
            session_factory=session_factory,
            actor_user_id=actor_user_id,
        ),
        erp_get_business_growth(
            redis_client=redis_client,
            tenant_id=tenant_id,
            session_factory=session_factory,
            actor_user_id=actor_user_id,
        ),
        get_unread_emails(),
        get_upcoming_events(),
    )


def _as_list(value: object) -> list[dict]:
    if isinstance(value, list):
        return [item for item in value if isinstance(item, dict)]
    if isinstance(value, dict):
        data = value.get("data")
        if isinstance(data, dict):
            return [data]
        if isinstance(data, list):
            return [item for item in data if isinstance(item, dict)]
        return [value]
    return []
