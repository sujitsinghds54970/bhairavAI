from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, HttpUrl, field_validator
from sqlalchemy import func, select

from src.api.dependencies import require_role
from src.core.rbac import UserRole
from src.core.tenant_context import current_tenant_id
from src.db.models.stripe_subscription import StripeSubscription
from src.db.models.tenant import Tenant
from src.db.models.user import User
from src.db.models.user_usage import UserUsage
from src.services.branding_service import BrandingService
from src.services.stripe_service import (
    StripeConfigurationError,
    StripeRequestError,
    set_manual_plan,
)

router = APIRouter(dependencies=[Depends(require_role("OWNER"))])
OwnerUser = Annotated[UUID, Depends(require_role("OWNER"))]


class PromotedMessageUpdate(BaseModel):
    content: str = Field(min_length=1, max_length=500)
    target_url: HttpUrl | None = None
    video_url: HttpUrl | None = None
    is_active: bool

    @field_validator("content")
    @classmethod
    def require_nonempty_content(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Promotion content cannot be empty.")
        return normalized

    @field_validator("target_url", "video_url")
    @classmethod
    def require_https_target(cls, value: HttpUrl | None) -> HttpUrl | None:
        if value is not None and value.scheme != "https":
            raise ValueError("Promotion URLs must use HTTPS.")
        return value


class PlanUpdate(BaseModel):
    plan: str

    @field_validator("plan")
    @classmethod
    def validate_plan(cls, value: str) -> str:
        if value not in {"free", "pro"}:
            raise ValueError("Plan must be 'free' or 'pro'.")
        return value


async def _public_tenant_id(request: Request) -> UUID:
    async with request.app.state.session_factory() as session:
        tenant_id = await session.scalar(select(Tenant.id).where(Tenant.slug == "public"))
    if tenant_id is None:
        raise HTTPException(status_code=503, detail="The public tenant is not initialized.")
    return tenant_id


@router.get("/users")
async def list_public_users(request: Request, _owner: OwnerUser) -> list[dict[str, object]]:
    tenant_id = await _public_tenant_id(request)
    context_token = current_tenant_id.set(tenant_id)
    try:
        async with request.app.state.session_factory() as session:
            rows = (
                await session.execute(
                    select(
                        User.id,
                        User.email,
                        User.created_at,
                        func.coalesce(func.sum(UserUsage.tokens_used), 0).label("tokens_used"),
                        StripeSubscription.plan,
                        StripeSubscription.status,
                    )
                    .outerjoin(
                        UserUsage,
                        (UserUsage.user_id == User.id)
                        & (UserUsage.tenant_id == tenant_id)
                        & (
                            UserUsage.period_start
                            == datetime.now(UTC).date().replace(day=1)
                        ),
                    )
                    .outerjoin(
                        StripeSubscription,
                        (StripeSubscription.user_id == User.id)
                        & (StripeSubscription.tenant_id == tenant_id),
                    )
                    .where(User.tenant_id == tenant_id, User.role == UserRole.PUBLIC)
                    .group_by(
                        User.id,
                        StripeSubscription.plan,
                        StripeSubscription.status,
                    )
                    .order_by(User.created_at.desc())
                )
            ).all()
        return [
            {
                "id": str(row.id),
                "email": row.email,
                "signup_date": row.created_at.isoformat(),
                "tokens_used": int(row.tokens_used),
                "plan": row.plan or "free",
                "subscription_status": row.status or "inactive",
            }
            for row in rows
        ]
    finally:
        current_tenant_id.reset(context_token)


@router.get("/subscriptions")
async def list_subscriptions(request: Request, _owner: OwnerUser) -> list[dict[str, object]]:
    tenant_id = await _public_tenant_id(request)
    context_token = current_tenant_id.set(tenant_id)
    try:
        async with request.app.state.session_factory() as session:
            rows = (
                await session.execute(
                    select(
                        User.email,
                        User.id,
                        StripeSubscription.plan,
                        StripeSubscription.status,
                        StripeSubscription.stripe_subscription_id,
                        StripeSubscription.current_period_end,
                    )
                    .select_from(User)
                    .outerjoin(
                        StripeSubscription,
                        (StripeSubscription.user_id == User.id)
                        & (StripeSubscription.tenant_id == tenant_id),
                    )
                    .where(User.tenant_id == tenant_id, User.role == UserRole.PUBLIC)
                    .order_by(User.created_at.desc())
                )
            ).all()
        return [
            {
                "user_id": str(user_id),
                "email": email,
                "plan": plan or "free",
                "status": status or "inactive",
                "stripe_subscription_id": stripe_subscription_id or "",
                "current_period_end": (
                    current_period_end.isoformat()
                    if current_period_end
                    else None
                ),
            }
            for email, user_id, plan, status, stripe_subscription_id, current_period_end in rows
        ]
    finally:
        current_tenant_id.reset(context_token)


@router.patch("/subscriptions/{user_id}")
async def update_subscription(
    user_id: UUID,
    body: PlanUpdate,
    request: Request,
    _owner: OwnerUser,
) -> dict[str, str]:
    tenant_id = await _public_tenant_id(request)
    try:
        return await set_manual_plan(
            request.app.state.session_factory,
            request.app.state.settings,
            user_id=user_id,
            tenant_id=tenant_id,
            plan=body.plan,
        )
    except StripeConfigurationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except StripeRequestError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get("/ads")
async def get_promotion(request: Request, _owner: OwnerUser) -> dict[str, object] | None:
    try:
        message = await BrandingService(request.app.state.session_factory).get_owner_settings()
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {
        "content": message.promo_content or "",
        "target_url": message.promo_target_url or "",
        "video_url": message.promo_video_url or "",
        "is_active": message.promo_is_active,
    }


@router.put("/ads")
async def update_promotion(
    body: PromotedMessageUpdate,
    request: Request,
    _owner: OwnerUser,
) -> dict[str, object]:
    try:
        message = await BrandingService(request.app.state.session_factory).update_promotion(
            content=body.content,
            target_url=str(body.target_url) if body.target_url else None,
            video_url=str(body.video_url) if body.video_url else None,
            is_active=body.is_active,
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {
        "content": message.content,
        "target_url": message.target_url,
        "video_url": message.video_url or "",
        "is_active": body.is_active,
    }
