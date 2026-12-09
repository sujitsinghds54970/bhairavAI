import hashlib
import hmac
import json
import re
import time
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urljoin
from uuid import UUID

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from src.core.config import Settings
from src.core.rbac import UserRole
from src.core.tenant_context import current_tenant_id
from src.db.models.stripe_subscription import StripeSubscription
from src.db.models.subscription_plan import SubscriptionPlan
from src.db.models.user import User

STRIPE_API_BASE = "https://api.stripe.com/v1/"


class StripeConfigurationError(RuntimeError):
    pass


class StripeRequestError(RuntimeError):
    pass


def _stripe_headers(settings: Settings) -> dict[str, str]:
    if not settings.stripe_api_key:
        raise StripeConfigurationError("Stripe is not configured.")
    return {"Authorization": f"Bearer {settings.stripe_api_key}"}


async def _stripe_request(
    method: str,
    path: str,
    settings: Settings,
    *,
    data: dict[str, str] | None = None,
) -> dict[str, Any]:
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            response = await client.request(
                method,
                urljoin(STRIPE_API_BASE, path),
                headers=_stripe_headers(settings),
                data=data,
            )
    except httpx.HTTPError as exc:
        raise StripeRequestError(f"Stripe request failed ({type(exc).__name__}).") from exc
    if not response.is_success:
        raise StripeRequestError(f"Stripe returned HTTP {response.status_code}.")
    try:
        result: Any = response.json()
    except ValueError as exc:
        raise StripeRequestError("Stripe returned an invalid response.") from exc
    if not isinstance(result, dict):
        raise StripeRequestError("Stripe returned an invalid response.")
    return result


async def create_checkout_session(
    session_factory: async_sessionmaker,
    settings: Settings,
    *,
    user_id: UUID,
    tenant_id: UUID,
) -> str:
    if not settings.stripe_pro_price_id:
        raise StripeConfigurationError("The Pro plan price is not configured.")
    context_token = current_tenant_id.set(tenant_id)
    try:
        async with session_factory() as session:
            user = await session.scalar(select(User).where(User.id == user_id))
        if user is None or user.role not in {UserRole.PUBLIC, UserRole.MEMBER}:
            raise StripeRequestError("Only public accounts can start a Pro checkout.")
        base_url = settings.public_web_url.rstrip("/")
        checkout_data = {
            "mode": "subscription",
            "line_items[0][price]": settings.stripe_pro_price_id,
            "line_items[0][quantity]": "1",
            "client_reference_id": str(user_id),
            "success_url": f"{base_url}/public-chat?checkout=success",
            "cancel_url": f"{base_url}/public-chat?checkout=cancelled",
            "metadata[user_id]": str(user_id),
            "metadata[tenant_id]": str(tenant_id),
            "subscription_data[metadata][user_id]": str(user_id),
            "subscription_data[metadata][tenant_id]": str(tenant_id),
        }
        if user.email:
            checkout_data["customer_email"] = user.email
        payload = await _stripe_request(
            "POST",
            "checkout/sessions",
            settings,
            data=checkout_data,
        )
    finally:
        current_tenant_id.reset(context_token)
    checkout_url = payload.get("url")
    if not isinstance(checkout_url, str) or not checkout_url.startswith("https://checkout.stripe.com/"):
        raise StripeRequestError("Stripe did not return a valid checkout URL.")
    return checkout_url


async def create_plan_checkout_session(
    session_factory: async_sessionmaker,
    settings: Settings,
    *,
    user_id: UUID,
    tenant_id: UUID,
    plan_id: UUID,
) -> str:
    context_token = current_tenant_id.set(tenant_id)
    try:
        async with session_factory() as session:
            user = await session.scalar(select(User).where(User.id == user_id))
            plan = await session.scalar(
                select(SubscriptionPlan).where(
                    SubscriptionPlan.id == plan_id,
                    SubscriptionPlan.tenant_id == tenant_id,
                    SubscriptionPlan.is_active.is_(True),
                )
            )
        if user is None or user.role not in {UserRole.PUBLIC, UserRole.MEMBER}:
            raise StripeRequestError("Only public accounts can start a plan checkout.")
        if plan is None:
            raise StripeRequestError("The selected subscription plan is unavailable.")
        if plan.price_cents == 0:
            raise StripeRequestError("Free plans do not require checkout.")
        if not plan.stripe_price_id:
            raise StripeConfigurationError("This plan has no configured Stripe Price ID.")
        if not re.fullmatch(r"price_[A-Za-z0-9]+", plan.stripe_price_id):
            raise StripeRequestError("The plan has an invalid Stripe Price ID.")
        price = await _stripe_request(
            "GET",
            f"prices/{plan.stripe_price_id}",
            settings,
        )
        recurring = price.get("recurring")
        if (
            price.get("active") is not True
            or price.get("unit_amount") != plan.price_cents
            or price.get("currency") != plan.currency
            or not isinstance(recurring, dict)
            or recurring.get("interval") != plan.billing_interval
            or recurring.get("interval_count") != 1
        ):
            raise StripeRequestError(
                "The Stripe Price ID must be active and match the plan amount, currency, "
                "and billing interval."
            )
        base_url = settings.public_web_url.rstrip("/")
        checkout_data = {
            "mode": "subscription",
            "line_items[0][price]": plan.stripe_price_id,
            "line_items[0][quantity]": "1",
            "client_reference_id": str(user_id),
            "success_url": f"{base_url}/public-chat?checkout=success",
            "cancel_url": f"{base_url}/public-chat?checkout=cancelled",
            "metadata[user_id]": str(user_id),
            "metadata[tenant_id]": str(tenant_id),
            "metadata[plan_id]": str(plan.id),
            "subscription_data[metadata][user_id]": str(user_id),
            "subscription_data[metadata][tenant_id]": str(tenant_id),
            "subscription_data[metadata][plan_id]": str(plan.id),
        }
        if user.email:
            checkout_data["customer_email"] = user.email
        payload = await _stripe_request(
            "POST",
            "checkout/sessions",
            settings,
            data=checkout_data,
        )
    finally:
        current_tenant_id.reset(context_token)
    checkout_url = payload.get("url")
    if not isinstance(checkout_url, str) or not checkout_url.startswith(
        "https://checkout.stripe.com/"
    ):
        raise StripeRequestError("Stripe did not return a valid checkout URL.")
    return checkout_url


def verify_stripe_signature(payload: bytes, signature: str, secret: str) -> bool:
    if not secret:
        return False
    fields = [part.split("=", 1) for part in signature.split(",") if "=" in part]
    timestamp = next((value for key, value in fields if key == "t"), None)
    signatures = [value for key, value in fields if key == "v1"]
    if timestamp is None or not signatures:
        return False
    try:
        timestamp_value = int(timestamp)
    except ValueError:
        return False
    if abs(int(time.time()) - timestamp_value) > 300:
        return False
    signed_payload = timestamp.encode() + b"." + payload
    expected = hmac.new(secret.encode(), signed_payload, hashlib.sha256).hexdigest()
    return any(hmac.compare_digest(expected, candidate) for candidate in signatures)


def _unix_datetime(value: object) -> datetime | None:
    if type(value) is not int:
        return None
    return datetime.fromtimestamp(value, tz=UTC)


async def sync_subscription_event(
    session_factory: async_sessionmaker,
    event_type: str,
    obj: dict[str, Any],
) -> None:
    metadata = obj.get("metadata")
    if not isinstance(metadata, dict):
        return
    try:
        user_id = UUID(str(metadata["user_id"]))
        tenant_id = UUID(str(metadata["tenant_id"]))
    except (KeyError, ValueError):
        return
    plan_id_value = metadata.get("plan_id")
    try:
        plan_id = UUID(str(plan_id_value)) if plan_id_value is not None else None
    except (TypeError, ValueError):
        return
    context_token = current_tenant_id.set(tenant_id)
    try:
        async with session_factory() as session, session.begin():
            subscription = await session.scalar(
                select(StripeSubscription).where(
                    StripeSubscription.user_id == user_id,
                    StripeSubscription.tenant_id == tenant_id,
                )
            )
            if subscription is None:
                subscription = StripeSubscription(
                    user_id=user_id,
                    tenant_id=tenant_id,
                    plan="free",
                    status="inactive",
                )
                session.add(subscription)
            plan = (
                await session.scalar(
                    select(SubscriptionPlan).where(
                        SubscriptionPlan.id == plan_id,
                        SubscriptionPlan.tenant_id == tenant_id,
                    )
                )
                if plan_id is not None
                else None
            )
            if plan_id is not None and plan is None:
                return
            if event_type == "checkout.session.completed":
                subscription.stripe_customer_id = obj.get("customer")
                subscription.stripe_subscription_id = obj.get("subscription")
                subscription.plan_id = plan.id if plan is not None else None
                subscription.plan = plan.name.casefold() if plan is not None else "pro"
                subscription.status = "active"
            elif event_type.startswith("customer.subscription."):
                status = obj.get("status")
                subscription.stripe_customer_id = obj.get("customer")
                subscription.stripe_subscription_id = obj.get("id")
                subscription.status = status if isinstance(status, str) else "inactive"
                is_active = subscription.status in {"active", "trialing"}
                subscription.plan_id = plan.id if is_active and plan is not None else None
                if not is_active:
                    subscription.plan = "free"
                elif plan is not None:
                    subscription.plan = plan.name.casefold()
                else:
                    subscription.plan = "pro"
                subscription.current_period_end = _unix_datetime(
                    obj.get("current_period_end")
                )
    finally:
        current_tenant_id.reset(context_token)


async def set_manual_plan(
    session_factory: async_sessionmaker,
    settings: Settings,
    *,
    user_id: UUID,
    tenant_id: UUID,
    plan: str,
) -> dict[str, str]:
    if plan not in {"free", "pro"}:
        raise ValueError("Plan must be 'free' or 'pro'.")
    context_token = current_tenant_id.set(tenant_id)
    try:
        async with session_factory() as session:
            user = await session.scalar(
                select(User).where(
                    User.id == user_id,
                    User.tenant_id == tenant_id,
                    User.role == UserRole.PUBLIC,
                )
            )
            if user is None:
                raise ValueError("The user is not a public account.")
            subscription = await session.scalar(
                select(StripeSubscription).where(
                    StripeSubscription.user_id == user_id,
                    StripeSubscription.tenant_id == tenant_id,
                )
            )
            if subscription and subscription.stripe_subscription_id:
                if plan == "free":
                    result = await _stripe_request(
                        "DELETE",
                        f"subscriptions/{subscription.stripe_subscription_id}",
                        settings,
                    )
                else:
                    remote = await _stripe_request(
                        "GET",
                        f"subscriptions/{subscription.stripe_subscription_id}",
                        settings,
                    )
                    items = remote.get("items")
                    data = items.get("data") if isinstance(items, dict) else None
                    if not isinstance(data, list) or not data or not isinstance(data[0], dict):
                        raise StripeRequestError("Stripe subscription has no price item.")
                    item_id = data[0].get("id")
                    if not isinstance(item_id, str) or not settings.stripe_pro_price_id:
                        raise StripeConfigurationError(
                            "The Stripe Pro plan price is not configured."
                        )
                    result = await _stripe_request(
                        "POST",
                        f"subscriptions/{subscription.stripe_subscription_id}",
                        settings,
                        data={
                            "items[0][id]": item_id,
                            "items[0][price]": settings.stripe_pro_price_id,
                            "proration_behavior": "create_prorations",
                        },
                    )
                remote_status = result.get("status")
                if isinstance(remote_status, str):
                    subscription.status = remote_status
                subscription.plan = (
                    "pro"
                    if plan == "pro" and subscription.status in {"active", "trialing"}
                    else "free"
                )
            else:
                if subscription is None:
                    subscription = StripeSubscription(
                        user_id=user_id,
                        tenant_id=tenant_id,
                        plan=plan,
                        status="manual" if plan == "pro" else "inactive",
                    )
                    session.add(subscription)
                else:
                    subscription.plan = plan
                    subscription.status = "manual" if plan == "pro" else "inactive"
            await session.commit()
        return {"plan": subscription.plan, "status": subscription.status}
    finally:
        current_tenant_id.reset(context_token)


def parse_stripe_event(payload: bytes) -> dict[str, Any]:
    try:
        result: Any = json.loads(payload)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("Stripe webhook body is not valid JSON.") from exc
    if not isinstance(result, dict):
        raise ValueError("Stripe webhook body must be a JSON object.")
    return result
