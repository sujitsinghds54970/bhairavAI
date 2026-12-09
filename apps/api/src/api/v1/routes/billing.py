from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request

from src.api.dependencies import get_current_tenant, get_current_user
from src.schemas.billing import SubscriptionPlanRead
from src.services.billing_service import get_usage_summary
from src.services.stripe_service import (
    StripeConfigurationError,
    StripeRequestError,
    create_checkout_session,
    create_plan_checkout_session,
)
from src.services.subscription_plan_service import SubscriptionPlanService

router = APIRouter(dependencies=[Depends(get_current_tenant)])


@router.get("/usage")
async def get_billing_usage(
    request: Request,
    user_id: Annotated[UUID, Depends(get_current_user)],
) -> dict[str, int | str]:
    return await get_usage_summary(
        request.app.state.session_factory,
        user_id=user_id,
        tenant_id=request.state.tenant_id,
    )


@router.post("/checkout")
async def create_pro_checkout(
    request: Request,
    user_id: Annotated[UUID, Depends(get_current_user)],
) -> dict[str, str]:
    try:
        url = await create_checkout_session(
            request.app.state.session_factory,
            request.app.state.settings,
            user_id=user_id,
            tenant_id=request.state.tenant_id,
        )
    except StripeConfigurationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except StripeRequestError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {"checkout_url": url}


@router.get("/plans", response_model=list[SubscriptionPlanRead])
async def list_public_plans(request: Request) -> list[SubscriptionPlanRead]:
    return await SubscriptionPlanService(request.app.state.session_factory).list_for_tenant(
        request.state.tenant_id,
        active_only=True,
    )


@router.post("/checkout/{plan_id}")
async def create_plan_checkout(
    plan_id: UUID,
    request: Request,
    user_id: Annotated[UUID, Depends(get_current_user)],
) -> dict[str, str]:
    try:
        url = await create_plan_checkout_session(
            request.app.state.session_factory,
            request.app.state.settings,
            user_id=user_id,
            tenant_id=request.state.tenant_id,
            plan_id=plan_id,
        )
    except StripeConfigurationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except StripeRequestError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {"checkout_url": url}
