import asyncio
from datetime import UTC, date, datetime, time, timedelta
from typing import Any, Protocol
from uuid import UUID
from zoneinfo import ZoneInfo

from redis.asyncio import Redis
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.agents.tools.erp_tools import (
    erp_get_business_growth,
    erp_get_outlet_performance,
    erp_get_patient_records,
    erp_get_staff_attendance,
)
from src.core.tenant_context import current_tenant_id
from src.db.models.audit_event import AuditEvent
from src.db.models.notification import MonitoringConfig, Notification
from src.services.monitoring_config import (
    MAX_CRITICAL_ALERTS_PER_CATEGORY_PER_DAY,
    MONITOR_INTERVAL_SECONDS,
    SUMMARY_HOUR,
    detect_anomalies,
)


class NotificationChannel(Protocol):
    async def deliver(self, *, tenant_id: UUID, title: str, message: str) -> None: ...


async def create_notification(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    tenant_id: UUID,
    category: str,
    severity: str,
    title: str,
    message: str,
    details: dict[str, Any] | None = None,
    actor_user_id: UUID | None = None,
) -> UUID:
    context_token = current_tenant_id.set(tenant_id)
    try:
        async with session_factory() as session, session.begin():
            notification = Notification(
                tenant_id=tenant_id,
                category=category,
                severity=severity,
                title=title,
                message=message,
                details=details or {},
            )
            session.add(notification)
            await session.flush()
            session.add(
                AuditEvent(
                    tenant_id=tenant_id,
                    actor_user_id=actor_user_id,
                    event_type="notification_created",
                    resource_type="notification",
                    resource_id=notification.id,
                    details={"category": category, "severity": severity},
                )
            )
            return notification.id
    finally:
        current_tenant_id.reset(context_token)


async def store_tool_audit_event(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    tenant_id: UUID,
    actor_user_id: UUID,
    conversation_id: UUID,
    agent: str,
    tool: str,
    event_type: str,
    details: dict[str, Any] | None = None,
) -> None:
    if event_type not in {"tool_execution_requested", "tool_execution_completed"}:
        raise ValueError("Unsupported tool audit event.")
    context_token = current_tenant_id.set(tenant_id)
    try:
        async with session_factory() as session, session.begin():
            session.add(
                AuditEvent(
                    tenant_id=tenant_id,
                    actor_user_id=actor_user_id,
                    event_type=event_type,
                    resource_type="agent_tool",
                    details={
                        "conversation_id": str(conversation_id),
                        "agent": agent,
                        "tool": tool,
                        **(details or {}),
                    },
                )
            )
    finally:
        current_tenant_id.reset(context_token)


async def get_monitor_config(
    session_factory: async_sessionmaker[AsyncSession],
    tenant_id: UUID,
) -> MonitoringConfig | None:
    context_token = current_tenant_id.set(tenant_id)
    try:
        async with session_factory() as session:
            return await session.scalar(
                select(MonitoringConfig).where(MonitoringConfig.tenant_id == tenant_id)
            )
    finally:
        current_tenant_id.reset(context_token)


async def set_monitor_enabled(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    tenant_id: UUID,
    enabled: bool,
) -> MonitoringConfig:
    context_token = current_tenant_id.set(tenant_id)
    try:
        async with session_factory() as session, session.begin():
            config = await session.scalar(
                select(MonitoringConfig)
                .where(MonitoringConfig.tenant_id == tenant_id)
                .with_for_update()
            )
            if config is None:
                config = MonitoringConfig(tenant_id=tenant_id, enabled=enabled)
                session.add(config)
            else:
                config.enabled = enabled
            return config
    finally:
        current_tenant_id.reset(context_token)


async def list_notifications(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    tenant_id: UUID,
    limit: int = 20,
) -> list[Notification]:
    context_token = current_tenant_id.set(tenant_id)
    try:
        async with session_factory() as session:
            result = await session.scalars(
                select(Notification)
                .where(Notification.tenant_id == tenant_id)
                .order_by(Notification.created_at.desc())
                .limit(limit)
            )
            return list(result)
    finally:
        current_tenant_id.reset(context_token)


async def mark_notification_read(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    tenant_id: UUID,
    notification_id: UUID,
) -> bool:
    context_token = current_tenant_id.set(tenant_id)
    try:
        async with session_factory() as session, session.begin():
            notification = await session.scalar(
                select(Notification).where(
                    Notification.id == notification_id,
                    Notification.tenant_id == tenant_id,
                )
            )
            if notification is None:
                return False
            notification.read_at = datetime.now(UTC)
            return True
    finally:
        current_tenant_id.reset(context_token)


async def monitor_business_health(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    tenant_id: UUID,
    redis_client: Redis | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    config = await get_monitor_config(session_factory, tenant_id)
    if config is None or not config.enabled:
        return {"enabled": False, "notifications_created": 0}
    current_time = now or datetime.now(UTC)
    if (
        config.last_cycle_at is not None
        and (current_time - config.last_cycle_at).total_seconds() < MONITOR_INTERVAL_SECONDS
    ):
        return {"enabled": True, "notifications_created": 0, "reason": "cycle_not_due"}
    tenant_local_time = current_time.astimezone(ZoneInfo(config.timezone))

    patients, staff, financials, outlets = await _fetch_health_data(
        redis_client=redis_client,
        tenant_id=tenant_id,
        session_factory=session_factory,
    )
    await _audit_monitor_reads(
        session_factory,
        tenant_id=tenant_id,
        sources={
            "erp_get_patient_records": patients["source"],
            "erp_get_staff_attendance": staff["source"],
            "erp_get_business_growth": financials["source"],
            "erp_get_outlet_performance": outlets["source"],
        },
    )
    patient_rows = _items(patients.get("data"))
    staff_rows = _items(staff.get("data"))
    finance_rows = _items(financials.get("data"))
    finance = finance_rows[0] if finance_rows else {}
    patient_count = int(finance.get("daily_patient_count", len(patient_rows)))
    previous_week_count = int(finance.get("previous_week_patient_count", patient_count))
    staff_by_shift: dict[str, list[dict[str, Any]]] = {}
    for row in staff_rows:
        if row.get("status") in {"present", "absent"}:
            staff_by_shift.setdefault(str(row.get("shift", "unknown")), []).append(row)
    absent_staff = sum(row.get("status") == "absent" for row in staff_rows)
    active_staff = sum(len(shift) for shift in staff_by_shift.values())
    max_shift_absence_percent = max(
        (
            sum(row.get("status") == "absent" for row in shift) / len(shift) * 100
            for shift in staff_by_shift.values()
            if shift
        ),
        default=0,
    )
    revenue = float(finance.get("revenue", 0))
    seven_day_average = float(finance.get("seven_day_average", 0))
    expenses_data = finance.get("expenses", [])
    expense_amounts = [
        float(item["amount"])
        for item in expenses_data
        if isinstance(item, dict) and isinstance(item.get("amount"), (int, float))
    ] if isinstance(expenses_data, list) else []
    normal_expense = float(finance.get("normal_daily_expense", 0))
    anomalies = detect_anomalies(
        patient_count=patient_count,
        previous_week_patient_count=previous_week_count,
        absent_staff=absent_staff,
        active_staff=active_staff,
        revenue=revenue,
        seven_day_average=seven_day_average,
        expenses=expense_amounts,
        normal_daily_expense=normal_expense,
        max_shift_absence_percent=max_shift_absence_percent,
    )
    notifications_created = 0
    critical_alerts: list[str] = []
    for anomaly in anomalies:
        if anomaly.severity in {"critical", "warning"}:
            category_alert_count = await _alert_count(
                session_factory,
                tenant_id=tenant_id,
                category=anomaly.category,
                day=tenant_local_time.date(),
                timezone=config.timezone,
                severity=anomaly.severity,
            )
            daily_limit = (
                MAX_CRITICAL_ALERTS_PER_CATEGORY_PER_DAY
                if anomaly.severity == "critical"
                else 1
            )
            if category_alert_count >= daily_limit:
                continue
        await create_notification(
            session_factory,
            tenant_id=tenant_id,
            category=anomaly.category,
            severity=anomaly.severity,
            title=anomaly.title,
            message=(
                f"{anomaly.message} Recommended action: {anomaly.recommended_action}"
            ),
            details={
                "metric": anomaly.metric,
                "change_percent": anomaly.change_percent,
                "recommended_action": anomaly.recommended_action,
                "data_sources": {
                    "patients": patients["source"],
                    "staff": staff["source"],
                    "financials": financials["source"],
                    "outlets": outlets["source"],
                },
                "external_email_requires_approval": anomaly.severity == "critical",
            },
        )
        notifications_created += 1
        if anomaly.severity == "critical":
            critical_alerts.append(
                f"{anomaly.title}: {anomaly.message} Recommended action: "
                f"{anomaly.recommended_action}"
            )

    summary_date = tenant_local_time.date().isoformat()
    summary_due = (
        tenant_local_time.hour >= SUMMARY_HOUR
        and config.last_summary_date != summary_date
    )
    if summary_due:
        await create_notification(
            session_factory,
            tenant_id=tenant_id,
            category="daily_summary",
            severity="info",
            title="Vaidyavihar daily summary",
            message=(
                f"Yesterday's revenue: ₹{revenue:,.0f}. Patient footfall today: "
                f"{patient_count}. Staff attendance: "
                f"{active_staff - absent_staff}/{active_staff} present."
            ),
            details={"revenue": revenue, "patient_count": patient_count},
        )
        notifications_created += 1

    context_token = current_tenant_id.set(tenant_id)
    try:
        async with session_factory() as session, session.begin():
            db_config = await session.scalar(
                select(MonitoringConfig)
                .where(MonitoringConfig.tenant_id == tenant_id)
                .with_for_update()
            )
            if db_config is not None and db_config.enabled:
                db_config.last_cycle_at = current_time
                if summary_due:
                    db_config.last_summary_date = summary_date
    finally:
        current_tenant_id.reset(context_token)
    return {
        "enabled": True,
        "notifications_created": notifications_created,
        "critical_alerts": critical_alerts,
        "metrics": {
            "revenue": revenue,
            "patient_count": patient_count,
            "staff_present": active_staff - absent_staff,
            "staff_total": active_staff,
        },
        "next_cycle_seconds": MONITOR_INTERVAL_SECONDS,
    }


async def _fetch_health_data(
    *,
    redis_client: Redis | None = None,
    tenant_id: UUID | None = None,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
) -> tuple[dict[str, Any], ...]:
    return tuple(
        await asyncio.gather(
            erp_get_patient_records(
                redis_client=redis_client,
                tenant_id=tenant_id,
                session_factory=session_factory,
            ),
            erp_get_staff_attendance(
                redis_client=redis_client,
                tenant_id=tenant_id,
                session_factory=session_factory,
            ),
            erp_get_business_growth(
                redis_client=redis_client,
                tenant_id=tenant_id,
                session_factory=session_factory,
            ),
            erp_get_outlet_performance(
                redis_client=redis_client,
                tenant_id=tenant_id,
                session_factory=session_factory,
            ),
        )
    )


async def _audit_monitor_reads(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    tenant_id: UUID,
    sources: dict[str, str],
) -> None:
    context_token = current_tenant_id.set(tenant_id)
    try:
        async with session_factory() as session, session.begin():
            session.add_all(
                AuditEvent(
                    tenant_id=tenant_id,
                    actor_user_id=None,
                    event_type="tool_execution_completed",
                    resource_type="agent_tool",
                    details={
                        "agent": "business_monitor",
                        "tool": tool_name,
                        "source": source,
                    },
                )
                for tool_name, source in sources.items()
            )
    finally:
        current_tenant_id.reset(context_token)


def _items(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    if isinstance(payload, dict):
        data = payload.get("data")
        if isinstance(data, dict):
            return [data]
        if isinstance(data, list):
            return [item for item in data if isinstance(item, dict)]
        for value in payload.values():
            if isinstance(value, list):
                return [item for item in value if isinstance(item, dict)]
        return [payload]
    return []


async def _alert_count(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    tenant_id: UUID,
    category: str,
    day: date,
    timezone: str,
    severity: str,
) -> int:
    context_token = current_tenant_id.set(tenant_id)
    try:
        day_start = datetime.combine(day, time.min, tzinfo=ZoneInfo(timezone)).astimezone(UTC)
        next_day_start = (day_start.astimezone(ZoneInfo(timezone)) + timedelta(days=1)).astimezone(
            UTC
        )
        async with session_factory() as session:
            return int(
                await session.scalar(
                    select(func.count(Notification.id)).where(
                        Notification.tenant_id == tenant_id,
                        Notification.category == category,
                        Notification.severity == severity,
                        Notification.created_at >= day_start,
                        Notification.created_at < next_day_start,
                    )
                )
                or 0
            )
    finally:
        current_tenant_id.reset(context_token)
