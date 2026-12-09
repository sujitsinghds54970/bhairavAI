import time
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, SecretStr
from sqlalchemy import select, text

from src.api.dependencies import require_role
from src.api.v1.routes.auth import limiter
from src.core.exceptions import AuthenticationError, ConflictError
from src.db.models.model_config import ModelConfig
from src.schemas.billing import SubscriptionPlanRead, SubscriptionPlanWrite
from src.schemas.model_config import (
    ModelSource,
    OwnerModelConfigRead,
    OwnerModelConfigUpdate,
)
from src.schemas.owner import (
    OwnerManagedUser,
    OwnerManagedUsersRead,
    OwnerPasswordUpdate,
    OwnerPhoneOtpUpdate,
    OwnerProfileRead,
    OwnerProfileUpdate,
)
from src.services.branding_service import BrandingService
from src.services.model_config_service import ModelConfigService
from src.services.owner_service import (
    change_owner_password,
    get_owner_profile,
    update_owner_profile,
)
from src.services.owner_voice_access_service import (
    OwnerVoiceAccessService,
    validate_private_sentence,
)
from src.services.subscription_plan_service import SubscriptionPlanService

router = APIRouter()
OwnerUser = Annotated[UUID, Depends(require_role("OWNER"))]


class VoiceAccessEnrollment(BaseModel):
    sentence: SecretStr = Field(min_length=15, max_length=64)
    confirmation: SecretStr = Field(min_length=15, max_length=64)


class VoiceAccessVerification(BaseModel):
    sentence: SecretStr = Field(min_length=15, max_length=64)


def _require_recent_passkey(request: Request) -> None:
    auth_method = getattr(request.state, "auth_method", None)
    auth_time = getattr(request.state, "auth_time", None)
    if auth_method != "passkey" or not isinstance(auth_time, int):
        raise HTTPException(
            status_code=403,
            detail="Recent passkey verification is required.",
        )
    if time.time() - auth_time > 300:
        raise HTTPException(
            status_code=403,
            detail="Passkey verification expired. Authenticate again.",
        )


def _check_owner_origin(request: Request) -> None:
    origin = request.headers.get("origin")
    if origin and origin not in request.app.state.settings.cors_origin_list:
        raise HTTPException(status_code=403, detail="Invalid request origin.")


@router.get("/settings/models", response_model=OwnerModelConfigRead)
async def read_model_settings(
    request: Request,
    _owner_id: OwnerUser,
) -> OwnerModelConfigRead:
    return await ModelConfigService(
        request.app.state.session_factory,
        request.app.state.settings,
    ).get(request.state.tenant_id)


@router.put("/settings/models", response_model=OwnerModelConfigRead)
async def update_model_settings(
    body: OwnerModelConfigUpdate,
    request: Request,
    _owner_id: OwnerUser,
) -> OwnerModelConfigRead:
    try:
        return await ModelConfigService(
            request.app.state.session_factory,
            request.app.state.settings,
        ).update(request.state.tenant_id, body)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.put("/settings/model-source")
async def update_model_source(
    body: dict[str, str],
    request: Request,
    _owner_id: OwnerUser,
) -> dict[str, str]:
    try:
        source = ModelSource(body.get("model_source", "").upper())
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="model_source must be CLOUD or LOCAL") from exc
    async with request.app.state.session_factory() as session, session.begin():
        record = await session.scalar(
            select(ModelConfig).where(ModelConfig.tenant_id == request.state.tenant_id)
        )
        if record is None:
            record = ModelConfig(id=uuid4(), tenant_id=request.state.tenant_id)
            session.add(record)
        record.model_source = source.value
    return {"model_source": source.value}


@router.get("/profile", response_model=OwnerProfileRead)
async def read_owner_profile(request: Request, owner_id: OwnerUser) -> OwnerProfileRead:
    user = await get_owner_profile(request.app.state.session_factory, owner_id)
    return OwnerProfileRead(email=user.email, username=user.username)


@router.put("/profile", response_model=OwnerProfileRead)
async def update_profile(
    body: OwnerProfileUpdate,
    request: Request,
    owner_id: OwnerUser,
) -> OwnerProfileRead:
    user = await update_owner_profile(
        request.app.state.session_factory,
        owner_id,
        email=body.email,
        username=body.username,
    )
    return OwnerProfileRead(email=user.email, username=user.username)


@router.put("/password")
async def update_password(
    body: OwnerPasswordUpdate,
    request: Request,
    owner_id: OwnerUser,
) -> dict[str, str]:
    await change_owner_password(
        request.app.state.session_factory,
        owner_id,
        current_password=body.current_password.get_secret_value(),
        new_password=body.new_password.get_secret_value(),
    )
    await request.app.state.redis.delete(
        f"voice-access:permit:{request.state.tenant_id}:{owner_id}"
    )
    return {"status": "password_updated"}


@router.get("/voice-access/status")
async def voice_access_status(
    request: Request,
    owner_id: OwnerUser,
) -> dict[str, bool | int]:
    service = OwnerVoiceAccessService(
        request.app.state.session_factory,
        request.app.state.redis,
    )
    return await service.status(owner_id, request.state.tenant_id)


@router.post("/voice-access/enroll")
@limiter.shared_limit("3/minute", scope="owner-voice-enroll")
async def enroll_voice_access(
    body: VoiceAccessEnrollment,
    request: Request,
    owner_id: OwnerUser,
) -> dict[str, bool | int]:
    _check_owner_origin(request)
    _require_recent_passkey(request)
    sentence = body.sentence.get_secret_value()
    confirmation = body.confirmation.get_secret_value()
    try:
        validate_private_sentence(sentence)
        service = OwnerVoiceAccessService(
            request.app.state.session_factory,
            request.app.state.redis,
        )
        return await service.enroll(
            owner_id,
            request.state.tenant_id,
            sentence,
            confirmation,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except ConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/voice-access/verify")
@limiter.shared_limit("5/minute", scope="owner-voice-verify")
async def verify_voice_access(
    body: VoiceAccessVerification,
    request: Request,
    owner_id: OwnerUser,
) -> dict[str, str | bool | int]:
    _check_owner_origin(request)
    service = OwnerVoiceAccessService(
        request.app.state.session_factory,
        request.app.state.redis,
    )
    try:
        return await service.verify(
            owner_id,
            request.state.tenant_id,
            body.sentence.get_secret_value(),
        )
    except AuthenticationError as exc:
        raise HTTPException(status_code=403, detail="Verification was unsuccessful.") from exc


@router.delete("/voice-access")
@limiter.shared_limit("5/minute", scope="owner-voice-revoke")
async def revoke_voice_access(
    request: Request,
    owner_id: OwnerUser,
) -> dict[str, bool]:
    _check_owner_origin(request)
    _require_recent_passkey(request)
    service = OwnerVoiceAccessService(
        request.app.state.session_factory,
        request.app.state.redis,
    )
    return await service.revoke(owner_id, request.state.tenant_id)


@router.get("/users", response_model=OwnerManagedUsersRead)
async def list_managed_users(
    request: Request,
    _owner_id: OwnerUser,
) -> OwnerManagedUsersRead:
    try:
        policy = await BrandingService(request.app.state.session_factory).get_public_settings(
            require_phone_otp_default=request.app.state.settings.require_phone_otp
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    async with request.app.state.session_factory() as session:
        rows = (
            await session.execute(text("SELECT * FROM public.bhairav_owner_list_public_users()"))
        ).mappings()
        users = [
            OwnerManagedUser(
                user_id=str(row["user_id"]),
                email=row["email"],
                phone_number=row["phone_number"],
                username=row["username"],
                full_name=row["full_name"],
                signup_method=row["signup_method"],
                created_at=row["created_at"],
                is_active=row["is_active"],
            )
            for row in rows
        ]
    return OwnerManagedUsersRead(users=users, require_phone_otp=policy.require_phone_otp)


@router.put("/phone-otp")
async def update_phone_otp_policy(
    body: OwnerPhoneOtpUpdate,
    request: Request,
    _owner_id: OwnerUser,
) -> dict[str, bool]:
    try:
        await BrandingService(request.app.state.session_factory).set_phone_otp_required(
            body.require_phone_otp
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"require_phone_otp": body.require_phone_otp}


@router.get("/settings/billing/plans", response_model=list[SubscriptionPlanRead])
async def list_subscription_plans(
    request: Request,
    _owner_id: OwnerUser,
) -> list[SubscriptionPlanRead]:
    return await SubscriptionPlanService(
        request.app.state.session_factory
    ).list_for_tenant(request.state.tenant_id, active_only=False)


@router.post("/settings/billing/plans", response_model=SubscriptionPlanRead)
async def create_subscription_plan(
    body: SubscriptionPlanWrite,
    request: Request,
    _owner_id: OwnerUser,
) -> SubscriptionPlanRead:
    try:
        return await SubscriptionPlanService(
            request.app.state.session_factory
        ).create(request.state.tenant_id, body)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.put("/settings/billing/plans/{plan_id}", response_model=SubscriptionPlanRead)
async def update_subscription_plan(
    plan_id: UUID,
    body: SubscriptionPlanWrite,
    request: Request,
    _owner_id: OwnerUser,
) -> SubscriptionPlanRead:
    try:
        return await SubscriptionPlanService(
            request.app.state.session_factory
        ).update(request.state.tenant_id, plan_id, body)
    except ValueError as exc:
        status_code = 404 if "not found" in str(exc).lower() else 409
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc


@router.delete("/settings/billing/plans/{plan_id}", status_code=204)
async def deactivate_subscription_plan(
    plan_id: UUID,
    request: Request,
    _owner_id: OwnerUser,
) -> None:
    try:
        await SubscriptionPlanService(
            request.app.state.session_factory
        ).deactivate(request.state.tenant_id, plan_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
