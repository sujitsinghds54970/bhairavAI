from typing import Any
from uuid import UUID

from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.agents.tools.finance_tools import parse_bank_email, sync_bank_transactions
from src.agents.tools.google_tools import get_bank_alert_emails
from src.core.config import Settings
from src.core.rbac import UserRole
from src.core.tenant_context import current_tenant_id
from src.db.models.user_tenant_access import UserTenantAccess
from src.services.notification_service import create_notification

_CURSOR_KEY = "finance:plaid:cursor"
_CYCLE_LOCK_SECONDS = 3_300
_SEEN_TTL_SECONDS = 90 * 24 * 60 * 60


async def run_finance_monitor_cycle(
    session_factory: async_sessionmaker[AsyncSession],
    redis_client: Redis,
    settings: Settings,
) -> dict[str, Any]:
    if not settings.finance_tenant_id or not settings.finance_user_id:
        return {"enabled": False, "reason": "Finance tenant/user binding is not configured."}

    tenant_id = UUID(settings.finance_tenant_id)
    user_id = UUID(settings.finance_user_id)
    lock_key = f"finance:monitor:lock:{tenant_id}"
    if not await redis_client.set(lock_key, "running", nx=True, ex=_CYCLE_LOCK_SECONDS):
        return {"enabled": True, "reason": "cycle_already_running"}

    tenant_token = current_tenant_id.set(tenant_id)
    try:
        async with session_factory() as session:
            access = await session.scalar(
                select(UserTenantAccess).where(
                    UserTenantAccess.user_id == user_id,
                    UserTenantAccess.tenant_id == tenant_id,
                    UserTenantAccess.role.in_([UserRole.OWNER, UserRole.ADMIN]),
                )
            )
        if access is None:
            raise RuntimeError("Finance monitor must be bound to a tenant Owner or Admin.")

        raw_cursor = await redis_client.get(f"{_CURSOR_KEY}:{tenant_id}")
        cursor = (
            raw_cursor.decode("utf-8")
            if isinstance(raw_cursor, bytes)
            else raw_cursor if isinstance(raw_cursor, str) else None
        )
        plaid_updates: list[dict[str, Any]] = []
        if settings.plaid_access_token:
            for _ in range(20):
                result = await sync_bank_transactions(cursor, settings)
                added = result.get("added", [])
                if isinstance(added, list):
                    plaid_updates.extend(item for item in added if isinstance(item, dict))
                next_cursor = result.get("next_cursor")
                has_more = bool(result.get("has_more"))
                if not isinstance(next_cursor, str) or not next_cursor:
                    if has_more:
                        raise RuntimeError(
                            "Plaid indicated more transactions without a sync cursor."
                        )
                    break
                cursor = next_cursor
                if not has_more:
                    break
            else:
                raise RuntimeError("Plaid sync exceeded the 20-page safety limit.")

        alert_count = 0
        threshold = settings.finance_alert_threshold_inr
        for transaction in plaid_updates:
            transaction_id = transaction.get("transaction_id")
            amount = transaction.get("amount")
            currency = transaction.get("iso_currency_code")
            if (
                not isinstance(transaction_id, str)
                or not isinstance(amount, (int, float))
                or currency != "INR"
                or amount < threshold
            ):
                continue
            seen_key = f"finance:transaction:{tenant_id}:{transaction_id}"
            if await redis_client.get(seen_key):
                continue
            merchant = transaction.get("merchant_name") or transaction.get("name") or "Unknown"
            await create_notification(
                session_factory,
                tenant_id=tenant_id,
                category="finance_large_transaction",
                severity="high",
                title="Large bank transaction detected",
                message=f"An INR {amount:,.2f} transaction was detected at {merchant}.",
                details={
                    "amount": amount,
                    "currency": currency,
                    "merchant": str(merchant)[:200],
                    "date": transaction.get("date"),
                    "source": "plaid",
                },
                actor_user_id=user_id,
            )
            await redis_client.set(seen_key, "1", ex=_SEEN_TTL_SECONDS)
            alert_count += 1

        if cursor:
            await redis_client.set(f"{_CURSOR_KEY}:{tenant_id}", cursor)

        email_result = await get_bank_alert_emails(settings)
        emails = email_result.get("emails", [])
        if isinstance(emails, list):
            for email in emails:
                if not isinstance(email, dict):
                    continue
                message_id = email.get("id")
                body = email.get("body")
                if not isinstance(message_id, str) or not isinstance(body, str):
                    continue
                seen_key = f"finance:bank-email:{tenant_id}:{message_id}"
                if await redis_client.get(seen_key):
                    continue
                parsed = parse_bank_email(body)
                if parsed.get("currency") != "INR" or not isinstance(
                    parsed.get("amount"), (int, float)
                ):
                    await redis_client.set(seen_key, "1", ex=_SEEN_TTL_SECONDS)
                    continue
                if parsed["amount"] < threshold:
                    await redis_client.set(seen_key, "1", ex=_SEEN_TTL_SECONDS)
                    continue
                vendor = parsed.get("vendor") or "Unknown"
                await create_notification(
                    session_factory,
                    tenant_id=tenant_id,
                    category="finance_large_transaction",
                    severity="high",
                    title="Large bank email alert detected",
                    message=(
                        f"An INR {parsed['amount']:,.2f} bank alert was detected"
                        f"{f' for {vendor}' if vendor != 'Unknown' else ''}."
                    ),
                    details={
                        "amount": parsed["amount"],
                        "currency": "INR",
                        "vendor": vendor,
                        "source": "gmail",
                        "email_id": message_id,
                    },
                    actor_user_id=user_id,
                )
                await redis_client.set(seen_key, "1", ex=_SEEN_TTL_SECONDS)
                alert_count += 1

        return {
            "enabled": True,
            "transactions_scanned": len(plaid_updates),
            "alerts_created": alert_count,
        }
    finally:
        current_tenant_id.reset(tenant_token)
        await redis_client.delete(lock_key)
