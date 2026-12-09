import json
import secrets
from io import BytesIO
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, Response, UploadFile
from jose import JWTError, jwt
from slowapi import Limiter
from slowapi.util import get_remote_address
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from webauthn.helpers.exceptions import WebAuthnException

from src.api.dependencies import get_current_tenant_user, require_role
from src.core.config import Settings
from src.core.exceptions import (
    AuthenticationError,
    AuthorizationError,
    ConflictError,
)
from src.core.logging import get_logger
from src.core.rbac import UserRole
from src.core.security import create_access_token, verify_access_token
from src.db.models.tenant import Tenant
from src.db.models.user import User
from src.db.models.user_tenant_access import UserTenantAccess
from src.infrastructure.phone_sms import SmsDeliveryError
from src.schemas.auth import (
    AuthResponse,
    AuthStatusResponse,
    PasswordLoginRequest,
    PhoneNumberRequest,
    PhoneOtpPolicyRead,
    PhoneOtpVerifyRequest,
    PhoneSignupRequest,
    PublicPasswordLoginRequest,
    PublicSignupRequest,
    SelectTenantRequest,
    WebAuthnRequest,
)
from src.schemas.public_account import (
    PublicAccountPasswordUpdate,
    PublicAccountProfileRead,
    PublicAccountProfileUpdate,
)
from src.schemas.rbac import (
    CreateTenantRequest,
    CurrentUserRead,
    InvitedUserCredentials,
    InviteUserRequest,
    TenantSummary,
    UpdateTenantUserRoleRequest,
    UserSummary,
)
from src.services.auth_service import (
    complete_owner_setup,
    create_authentication_options,
    create_registration_options,
    delete_user_credential,
    list_user_credentials,
    owner_setup_required,
    register_public_member,
    register_public_phone_member,
    save_registration,
    verify_authentication,
    verify_public_user_password,
    verify_user_password,
)
from src.services.branding_service import BrandingService
from src.services.phone_auth_service import (
    consume_phone_otp,
    normalize_phone_number,
    request_phone_otp,
    verify_phone_otp,
)
from src.services.public_account_service import (
    change_public_account_password,
    get_public_account_profile,
    update_public_account_profile,
)
from src.services.rbac_service import (
    create_tenant_for_owner,
    invite_tenant_user,
    list_tenant_users,
    list_user_tenants,
    revoke_tenant_user_access,
    update_tenant_user_role,
)
from src.services.social_auth_service import provision_social_user
from src.services.voice_service import VoiceBiometricsService

router = APIRouter()
limiter = Limiter(key_func=get_remote_address, default_limits=[])
logger = get_logger(__name__)
AuthenticatedUser = Annotated[UUID, Depends(get_current_tenant_user)]
PublicAccountUser = Annotated[UUID, Depends(require_role("MEMBER", "PUBLIC"))]
_ACCESS_COOKIE = "bhairav_access_token"
_FLOW_COOKIE = "bhairav_webauthn_flow"
_FLOW_TTL_SECONDS = 300
_WEBAUTHN_FLOW_PATH = "/api/v1/auth/webauthn"
_PASSKEY_FLOW_PATH = "/api/v1/auth/passkey"
_MAX_AUDIO_BYTES = 10 * 1024 * 1024
_SOCIAL_TOKEN_ISSUER = "bhairav-web"
_SOCIAL_TOKEN_AUDIENCE = "bhairav-api-social"


def _session_factory(request: Request) -> async_sessionmaker[AsyncSession]:
    return request.app.state.session_factory


def _settings(request: Request) -> Settings:
    return request.app.state.settings


@router.post("/social")
async def social_login(request: Request) -> dict[str, str]:
    settings = _settings(request)
    if len(settings.nextauth_secret) < 32:
        raise HTTPException(status_code=503, detail="Social login is not configured.")
    authorization = request.headers.get("authorization", "")
    scheme, _, credential = authorization.partition(" ")
    if scheme.casefold() != "bearer" or not credential:
        raise AuthenticationError("A trusted social identity token is required.")
    try:
        claims = jwt.decode(
            credential,
            settings.nextauth_secret,
            algorithms=["HS256"],
            audience=_SOCIAL_TOKEN_AUDIENCE,
            issuer=_SOCIAL_TOKEN_ISSUER,
            options={"require_exp": True, "require_iss": True, "require_aud": True},
        )
    except JWTError as exc:
        raise AuthenticationError("The social identity token is invalid or expired.") from exc
    provider = claims.get("provider")
    subject = claims.get("sub")
    email = claims.get("email")
    full_name = claims.get("name")
    email_verified = claims.get("email_verified") is True
    if (
        not isinstance(provider, str)
        or not isinstance(subject, str)
        or (email is not None and not isinstance(email, str))
        or (full_name is not None and not isinstance(full_name, str))
    ):
        raise AuthenticationError("The social identity token is incomplete.")
    try:
        return await provision_social_user(
            _session_factory(request),
            provider=provider,
            subject=subject,
            email=email,
            email_verified=email_verified,
            full_name=full_name,
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


def _check_origin(request: Request, settings: Settings) -> None:
    origin = request.headers.get("origin")
    if origin not in settings.cors_origin_list:
        raise AuthenticationError("Request origin is not allowed")


def _set_access_cookie(response: Response, token: str, settings: Settings) -> None:
    response.set_cookie(
        key=_ACCESS_COOKIE,
        value=token,
        httponly=True,
        secure=True,
        samesite="strict",
        max_age=settings.access_token_expire_minutes * 60,
        path="/",
    )


async def _issue_access_token(
    request: Request,
    response: Response,
    user_id: UUID,
    *,
    auth_method: str,
    settings: Settings,
    tenant_id: UUID | None = None,
    is_saas_admin: bool = False,
    extra_claims: dict[str, Any] | None = None,
) -> None:
    async with _session_factory(request)() as session:
        statement = select(UserTenantAccess).where(UserTenantAccess.user_id == user_id)
        if tenant_id is not None:
            statement = statement.where(UserTenantAccess.tenant_id == tenant_id)
        access = await session.scalar(statement.order_by(UserTenantAccess.created_at).limit(1))
    if access is None:
        raise AuthorizationError("User has no access to the selected tenant")
    role = (
        "SUPER_ADMIN" if settings.deployment_mode == "saas" and is_saas_admin else access.role.value
    )
    claims: dict[str, Any] = {
        "tenant_id": str(access.tenant_id),
        "role": role,
        "roles": [role],
        "auth_method": auth_method,
    }
    if extra_claims:
        claims.update(extra_claims)
    token = create_access_token(subject=str(user_id), claims=claims, settings=settings)
    _set_access_cookie(response, token, settings)


def _set_flow_cookie(response: Response, flow_id: str, *, path: str) -> None:
    response.set_cookie(
        key=_FLOW_COOKIE,
        value=flow_id,
        httponly=True,
        secure=True,
        samesite="strict",
        max_age=_FLOW_TTL_SECONDS,
        path=path,
    )


async def _store_flow(
    request: Request,
    response: Response,
    *,
    purpose: str,
    challenge: str,
    user_id: str | None,
    cookie_path: str = _WEBAUTHN_FLOW_PATH,
    actor_user_id: str | None = None,
) -> None:
    flow_id = secrets.token_urlsafe(32)
    record = json.dumps(
        {
            "purpose": purpose,
            "challenge": challenge,
            "user_id": user_id,
            "actor_user_id": actor_user_id,
        }
    )
    await request.app.state.redis.set(
        f"auth:webauthn:{flow_id}",
        record,
        ex=_FLOW_TTL_SECONDS,
    )
    _set_flow_cookie(response, flow_id, path=cookie_path)


async def _take_flow(
    request: Request,
    response: Response,
    purpose: str,
    *,
    cookie_path: str = _WEBAUTHN_FLOW_PATH,
) -> dict[str, Any]:
    flow_id = request.cookies.get(_FLOW_COOKIE)
    response.delete_cookie(
        key=_FLOW_COOKIE,
        path=cookie_path,
        secure=True,
        httponly=True,
        samesite="strict",
    )
    if not flow_id:
        raise AuthenticationError("Passkey ceremony expired; start again")
    raw_record = await request.app.state.redis.getdel(f"auth:webauthn:{flow_id}")
    if not isinstance(raw_record, str):
        raise AuthenticationError("Passkey ceremony expired; start again")
    try:
        record = json.loads(raw_record)
    except json.JSONDecodeError as exc:
        raise AuthenticationError("Passkey ceremony state is invalid") from exc
    if not isinstance(record, dict) or record.get("purpose") != purpose:
        raise AuthenticationError("Passkey ceremony does not match this request")
    return record


async def _read_audio(audio: UploadFile) -> bytes:
    accepted_audio_types = {
        "audio/wav",
        "audio/x-wav",
        "audio/wave",
        "audio/webm",
        "audio/ogg",
        "audio/mp4",
        "audio/mpeg",
        "application/octet-stream",
    }
    if audio.content_type not in accepted_audio_types:
        raise HTTPException(status_code=415, detail="Upload a supported audio recording")
    payload = await audio.read(_MAX_AUDIO_BYTES + 1)
    if len(payload) > _MAX_AUDIO_BYTES:
        raise HTTPException(status_code=413, detail="Audio recording exceeds the 10 MB limit")
    if not payload:
        raise HTTPException(status_code=400, detail="Audio recording is empty")
    try:
        from pydub import AudioSegment
        from pydub.exceptions import CouldntDecodeError

        recording = AudioSegment.from_file(BytesIO(payload))
    except (CouldntDecodeError, FileNotFoundError, OSError) as exc:
        logger.exception("audio_decode_failed")
        raise HTTPException(
            status_code=415,
            detail="Could not decode audio. Install ffmpeg to process this recording format.",
        ) from exc
    if recording.duration_seconds < 2 or recording.duration_seconds > 20:
        raise HTTPException(
            status_code=400,
            detail="Audio recording must be between 2 and 20 seconds",
        )
    normalized = recording.set_channels(1).set_frame_rate(16_000).set_sample_width(2)
    wav_buffer = BytesIO()
    normalized.export(wav_buffer, format="wav")
    return wav_buffer.getvalue()


async def _ensure_voice_models(request: Request) -> None:
    warmup_task = getattr(request.app.state, "voice_model_warmup", None)
    if warmup_task is not None and not await warmup_task:
        raise HTTPException(
            status_code=503,
            detail="Voice models could not be initialized. Check the API logs.",
        )
    try:
        await VoiceBiometricsService().warmup()
    except Exception as exc:
        logger.exception("voice_model_initialization_failed")
        raise HTTPException(
            status_code=503,
            detail="Voice models are temporarily unavailable.",
        ) from exc


@router.get("/status", response_model=AuthStatusResponse)
async def get_auth_status(request: Request) -> AuthStatusResponse:
    return AuthStatusResponse(
        setup_required=(
            request.app.state.settings.deployment_mode == "personal"
            and await owner_setup_required(_session_factory(request))
        ),
        deployment_mode=request.app.state.settings.deployment_mode,
    )


@router.post("/setup", response_model=AuthResponse, status_code=201)
async def setup_owner(
    request: Request,
    response: Response,
    password: Annotated[str, Form(..., min_length=12, max_length=256)],
    passphrase: Annotated[str, Form(..., min_length=8, max_length=256)],
    voice_sample: Annotated[UploadFile, File(...)],
) -> AuthResponse:
    settings = _settings(request)
    _check_origin(request, settings)
    if not await owner_setup_required(_session_factory(request)):
        raise AuthenticationError("Owner setup has already been completed")
    audio = await _read_audio(voice_sample)
    warmup_task = getattr(request.app.state, "voice_model_warmup", None)
    if warmup_task is not None and not await warmup_task:
        raise HTTPException(
            status_code=503,
            detail=(
                "Voice models could not be initialized. Check the API logs and restart "
                "the API before trying setup again."
            ),
        )
    try:
        embedding = await VoiceBiometricsService().enroll(
            audio,
            passphrase,
            settings=settings,
        )
    except AuthenticationError:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception:
        logger.exception("voice_enrollment_failed_during_owner_setup")
        raise HTTPException(
            status_code=503,
            detail=(
                "Voice enrollment is temporarily unavailable. "
                "Owner setup was not completed; please try again later."
            ),
        ) from None

    owner = await complete_owner_setup(
        _session_factory(request),
        master_password=password,
        voice_passphrase=passphrase,
        voice_embedding=embedding,
        settings=settings,
    )
    await _issue_access_token(
        request,
        response,
        owner.id,
        auth_method="setup",
        settings=settings,
    )
    return AuthResponse(status="authenticated")


@router.post("/signup", response_model=AuthResponse, status_code=201)
@limiter.shared_limit("5/minute", scope="owner-login")
async def public_signup(
    request: Request,
    response: Response,
    body: PublicSignupRequest,
) -> AuthResponse:
    settings = _settings(request)
    _check_origin(request, settings)
    user = await register_public_member(
        _session_factory(request),
        full_name=body.full_name,
        email=body.email,
        password=body.password.get_secret_value(),
        username=body.username,
    )
    await _issue_access_token(
        request,
        response,
        user.id,
        auth_method="signup",
        settings=settings,
    )
    return AuthResponse(status="authenticated")


async def _phone_otp_required(request: Request) -> bool:
    try:
        branding = await BrandingService(_session_factory(request)).get_public_settings(
            require_phone_otp_default=_settings(request).require_phone_otp
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return branding.require_phone_otp


@router.get("/phone/config", response_model=PhoneOtpPolicyRead)
async def phone_auth_config(request: Request) -> PhoneOtpPolicyRead:
    return PhoneOtpPolicyRead(require_phone_otp=await _phone_otp_required(request))


@router.post("/phone/request-otp")
@limiter.shared_limit("5/minute", scope="public-phone-otp")
async def request_phone_verification_code(
    body: PhoneNumberRequest,
    request: Request,
) -> dict[str, str]:
    if not await _phone_otp_required(request):
        raise HTTPException(status_code=409, detail="Phone OTP verification is not enabled.")
    settings = _settings(request)
    _check_origin(request, settings)
    try:
        debug_code = await request_phone_otp(
            request.app.state.redis,
            normalize_phone_number(body.phone_number),
            settings,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except ConflictError as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from exc
    except SmsDeliveryError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    result = {"status": "sent"}
    if debug_code is not None:
        result["debug_code"] = debug_code
    return result


@router.post("/phone/signup", response_model=AuthResponse, status_code=201)
@limiter.shared_limit("5/minute", scope="public-phone-signup")
async def public_phone_signup(
    body: PhoneSignupRequest,
    request: Request,
    response: Response,
) -> AuthResponse:
    if await _phone_otp_required(request):
        raise HTTPException(
            status_code=409,
            detail="Verify your phone number before creating an account.",
        )
    settings = _settings(request)
    _check_origin(request, settings)
    user = await register_public_phone_member(
        _session_factory(request),
        username=body.username,
        phone_number=normalize_phone_number(body.phone_number),
        password=body.password.get_secret_value(),
    )
    await _issue_access_token(
        request,
        response,
        user.id,
        auth_method="phone_signup",
        settings=settings,
    )
    return AuthResponse(status="authenticated")


@router.post("/phone/verify-otp", response_model=AuthResponse, status_code=201)
@limiter.shared_limit("5/minute", scope="public-phone-signup")
async def verify_phone_signup_code(
    body: PhoneOtpVerifyRequest,
    request: Request,
    response: Response,
) -> AuthResponse:
    if not await _phone_otp_required(request):
        raise HTTPException(status_code=409, detail="Phone OTP verification is not enabled.")
    settings = _settings(request)
    _check_origin(request, settings)
    phone_number = normalize_phone_number(body.phone_number)
    if not await verify_phone_otp(
        request.app.state.redis,
        phone_number,
        body.code,
        settings,
    ):
        raise AuthenticationError("The verification code is incorrect.")
    user = await register_public_phone_member(
        _session_factory(request),
        username=body.username,
        phone_number=phone_number,
        password=body.password.get_secret_value(),
    )
    await consume_phone_otp(request.app.state.redis, phone_number)
    await _issue_access_token(
        request,
        response,
        user.id,
        auth_method="phone_otp_signup",
        settings=settings,
    )
    return AuthResponse(status="authenticated")


@router.post("/login", response_model=AuthResponse)
@limiter.shared_limit("5/minute", scope="owner-login")
async def password_login(
    request: Request,
    response: Response,
    body: PasswordLoginRequest,
) -> AuthResponse:
    settings = _settings(request)
    _check_origin(request, settings)
    user = await verify_user_password(
        _session_factory(request),
        body.email,
        body.master_password.get_secret_value(),
    )
    if user.role is not UserRole.OWNER:
        raise AuthenticationError("This sign-in is reserved for the Super CEO account.")
    await _issue_access_token(
        request,
        response,
        user.id,
        auth_method="password",
        settings=settings,
        is_saas_admin=settings.is_saas_admin_email(user.email),
    )
    return AuthResponse(
        status="authenticated",
        is_saas_admin=settings.is_saas_admin_email(user.email),
    )


@router.post("/public-login", response_model=AuthResponse)
@limiter.shared_limit("5/minute", scope="owner-login")
async def public_password_login(
    request: Request,
    response: Response,
    body: PublicPasswordLoginRequest,
) -> AuthResponse:
    settings = _settings(request)
    _check_origin(request, settings)
    user = await verify_public_user_password(
        _session_factory(request),
        body.identifier or body.email or "",
        body.master_password.get_secret_value(),
    )
    if user.role is not UserRole.MEMBER:
        raise AuthenticationError("Public email sign-in is available to member accounts only.")
    await _issue_access_token(
        request,
        response,
        user.id,
        auth_method="public_password",
        settings=settings,
    )
    return AuthResponse(status="authenticated")


@router.post("/logout")
async def logout(request: Request, response: Response) -> dict[str, str]:
    _check_origin(request, _settings(request))
    access_token = request.cookies.get(_ACCESS_COOKIE)
    if access_token:
        try:
            claims = verify_access_token(access_token, _settings(request))
            user_id = UUID(claims["sub"])
            tenant_id = UUID(claims["tenant_id"])
            await request.app.state.redis.delete(
                f"voice-access:permit:{tenant_id}:{user_id}"
            )
        except (AuthenticationError, KeyError, TypeError, ValueError):
            pass
    response.delete_cookie(
        key=_ACCESS_COOKIE,
        path="/",
        secure=True,
        httponly=True,
        samesite="strict",
    )
    return {"status": "logged_out"}


@router.get("/public/profile", response_model=PublicAccountProfileRead)
async def get_public_profile(
    request: Request,
    user_id: PublicAccountUser,
) -> PublicAccountProfileRead:
    user = await get_public_account_profile(_session_factory(request), user_id)
    return PublicAccountProfileRead(
        email=user.email,
        username=user.username,
        full_name=user.full_name,
        phone_number=user.phone_number,
    )


@router.put("/public/profile", response_model=PublicAccountProfileRead)
async def update_public_profile(
    body: PublicAccountProfileUpdate,
    request: Request,
    user_id: PublicAccountUser,
) -> PublicAccountProfileRead:
    user = await update_public_account_profile(
        _session_factory(request),
        user_id,
        full_name=body.full_name,
        email=body.email,
        username=body.username,
    )
    return PublicAccountProfileRead(
        email=user.email,
        username=user.username,
        full_name=user.full_name,
        phone_number=user.phone_number,
    )


@router.put("/public/password")
async def update_public_password(
    body: PublicAccountPasswordUpdate,
    request: Request,
    user_id: PublicAccountUser,
) -> dict[str, str]:
    await change_public_account_password(
        _session_factory(request),
        user_id,
        current_password=body.current_password.get_secret_value(),
        new_password=body.new_password.get_secret_value(),
    )
    return {"status": "password_updated"}


@router.post("/webauthn/register")
async def register_passkey(
    request: Request,
    response: Response,
    body: WebAuthnRequest,
    user_id: AuthenticatedUser,
) -> dict[str, Any]:
    if body.credential is None:
        return await _registration_options(
            request,
            response,
            user_id,
            cookie_path=_WEBAUTHN_FLOW_PATH,
        )
    return await _registration_verify(
        request,
        response,
        body,
        user_id,
        cookie_path=_WEBAUTHN_FLOW_PATH,
    )


async def _registration_options(
    request: Request,
    response: Response,
    user_id: UUID,
    *,
    cookie_path: str,
) -> dict[str, Any]:
    settings = _settings(request)
    _check_origin(request, settings)
    session_factory = _session_factory(request)
    async with session_factory() as session:
        user = await session.get(User, user_id)
        if user is None or not user.is_active:
            raise AuthenticationError("User account is not configured")
        credentials = await list_user_credentials(session, user.id)
        options_json, challenge = create_registration_options(user, credentials, settings)
    options = json.loads(options_json)
    await _store_flow(
        request,
        response,
        purpose="registration",
        challenge=challenge,
        user_id=str(user_id),
        cookie_path=cookie_path,
    )
    return {"stage": "options", "options": options}


async def _registration_verify(
    request: Request,
    response: Response,
    body: WebAuthnRequest,
    user_id: UUID,
    *,
    cookie_path: str,
) -> dict[str, Any]:
    settings = _settings(request)
    _check_origin(request, settings)
    if body.credential is None:
        raise AuthenticationError("Passkey registration response is required")
    flow = await _take_flow(
        request,
        response,
        "registration",
        cookie_path=cookie_path,
    )
    if flow.get("user_id") != str(user_id) or not isinstance(flow.get("challenge"), str):
        raise AuthenticationError("Passkey registration does not match this session")
    try:
        async with _session_factory(request)() as session:
            user = await session.get(User, user_id)
            if user is None:
                raise AuthenticationError("User account is not configured")
            credential = await save_registration(
                session,
                user=user,
                credential=body.credential,
                challenge=flow["challenge"],
                device_name=body.device_name,
                settings=settings,
            )
    except WebAuthnException as exc:
        raise AuthenticationError("Passkey registration could not be verified") from exc
    return {"stage": "registered", "credential_id": credential.id.hex}


@router.post("/webauthn/login")
@limiter.shared_limit("5/minute", scope="owner-login")
async def passkey_login(
    request: Request,
    response: Response,
    body: WebAuthnRequest,
) -> dict[str, Any]:
    if body.credential is None:
        return await _authentication_options(
            request,
            response,
            cookie_path=_WEBAUTHN_FLOW_PATH,
        )
    return await _authentication_verify(
        request,
        response,
        body,
        cookie_path=_WEBAUTHN_FLOW_PATH,
    )


async def _authentication_options(
    request: Request,
    response: Response,
    *,
    cookie_path: str,
) -> dict[str, Any]:
    settings = _settings(request)
    _check_origin(request, settings)
    session_factory = _session_factory(request)
    async with session_factory() as session:
        options_json, challenge = await create_authentication_options(session, settings)
    if not json.loads(options_json).get("allowCredentials"):
        raise AuthenticationError("No passkeys are registered")
    await _store_flow(
        request,
        response,
        purpose="authentication",
        challenge=challenge,
        user_id=None,
        cookie_path=cookie_path,
    )
    return {"stage": "options", "options": json.loads(options_json)}


async def _authentication_verify(
    request: Request,
    response: Response,
    body: WebAuthnRequest,
    *,
    cookie_path: str,
) -> dict[str, Any]:
    settings = _settings(request)
    _check_origin(request, settings)
    if body.credential is None:
        raise AuthenticationError("Passkey authentication response is required")
    flow = await _take_flow(
        request,
        response,
        "authentication",
        cookie_path=cookie_path,
    )
    challenge = flow.get("challenge")
    if not isinstance(challenge, str):
        raise AuthenticationError("Passkey ceremony state is invalid")
    try:
        async with _session_factory(request)() as session:
            user = await verify_authentication(
                session,
                credential=body.credential,
                challenge=challenge,
                settings=settings,
            )
    except WebAuthnException as exc:
        raise AuthenticationError("Passkey authentication failed") from exc
    if user.role is not UserRole.OWNER:
        raise AuthenticationError("This sign-in is reserved for the Super CEO account.")
    await _issue_access_token(
        request,
        response,
        user.id,
        auth_method="passkey",
        settings=settings,
        is_saas_admin=settings.is_saas_admin_email(user.email),
    )
    return {
        "stage": "authenticated",
        "is_saas_admin": settings.is_saas_admin_email(user.email),
    }


@router.post("/passkey/register/options")
async def passkey_registration_options(
    request: Request,
    response: Response,
    user_id: AuthenticatedUser,
) -> dict[str, Any]:
    return await _registration_options(
        request,
        response,
        user_id,
        cookie_path=_PASSKEY_FLOW_PATH,
    )


@router.post("/passkey/register/verify")
async def passkey_registration_verify(
    request: Request,
    response: Response,
    body: WebAuthnRequest,
    user_id: AuthenticatedUser,
) -> dict[str, Any]:
    return await _registration_verify(
        request,
        response,
        body,
        user_id,
        cookie_path=_PASSKEY_FLOW_PATH,
    )


@router.post("/passkey/login/options")
@limiter.shared_limit("5/minute", scope="owner-login")
async def passkey_authentication_options(
    request: Request,
    response: Response,
) -> dict[str, Any]:
    return await _authentication_options(
        request,
        response,
        cookie_path=_PASSKEY_FLOW_PATH,
    )


@router.post("/passkey/login/verify")
@limiter.shared_limit("5/minute", scope="owner-login")
async def passkey_authentication_verify(
    request: Request,
    response: Response,
    body: WebAuthnRequest,
) -> dict[str, Any]:
    return await _authentication_verify(
        request,
        response,
        body,
        cookie_path=_PASSKEY_FLOW_PATH,
    )


@router.post("/voice/verify", response_model=AuthResponse)
@limiter.shared_limit("5/minute", scope="owner-login")
async def verify_voice_login(
    request: Request,
    response: Response,
    voice_passphrase: Annotated[str | None, Form()] = None,
    voice_audio: Annotated[UploadFile | None, File()] = None,
) -> AuthResponse:
    del request, response, voice_passphrase, voice_audio
    raise HTTPException(
        status_code=410,
        detail=(
            "Voice cannot authenticate an account. Use password, passkey, "
            "or another secure authentication method."
        ),
    )


@router.post("/voice-login", response_model=AuthResponse)
@limiter.shared_limit("5/minute", scope="owner-login")
async def voice_login(
    request: Request,
    response: Response,
    audio_file: Annotated[UploadFile | None, File()] = None,
    expected_text: Annotated[str | None, Form()] = None,
    user_id: Annotated[UUID | None, Form()] = None,
) -> AuthResponse:
    del request, response, audio_file, expected_text, user_id
    raise HTTPException(
        status_code=410,
        detail=(
            "Voice cannot authenticate an account. Use password, passkey, "
            "or another secure authentication method."
        ),
    )


@router.post("/voice/transcribe")
async def transcribe_voice(
    request: Request,
    audio_file: Annotated[UploadFile, File(...)],
    user_id: AuthenticatedUser,
) -> dict[str, str]:
    logger.debug("authenticated_voice_transcription_requested", user_id=str(user_id))
    _check_origin(request, _settings(request))
    await _ensure_voice_models(request)
    audio = await _read_audio(audio_file)
    try:
        transcript = await VoiceBiometricsService().transcribe(audio)
    except Exception as exc:
        logger.exception("voice_transcription_failed")
        raise HTTPException(
            status_code=503,
            detail="Voice transcription is temporarily unavailable.",
        ) from exc
    if not transcript.strip():
        raise HTTPException(status_code=422, detail="No speech was detected in the recording")
    return {"text": transcript.strip()}


@router.get("/webauthn/credentials")
async def list_passkeys(
    request: Request,
    user_id: AuthenticatedUser,
) -> list[dict[str, str]]:
    async with _session_factory(request)() as session:
        credentials = await list_user_credentials(session, user_id)
    return [
        {"id": str(credential.id), "device_name": credential.device_name}
        for credential in credentials
    ]


@router.delete("/webauthn/credentials/{credential_id}", status_code=204)
async def remove_passkey(
    credential_id: UUID,
    request: Request,
    response: Response,
    user_id: AuthenticatedUser,
) -> Response:
    _check_origin(request, _settings(request))
    await delete_user_credential(_session_factory(request), user_id, credential_id)
    await request.app.state.redis.delete(
        f"voice-access:permit:{request.state.tenant_id}:{user_id}"
    )
    return Response(status_code=204)


@router.get("/me", response_model=CurrentUserRead)
async def get_current_user_info(
    request: Request,
    user_id: AuthenticatedUser,
) -> CurrentUserRead:
    async with _session_factory(request)() as session:
        user = await session.get(User, user_id)
        if user is None:
            raise AuthenticationError("User account is not active")
    tenants = await list_user_tenants(_session_factory(request), user_id=user_id)
    return CurrentUserRead(
        id=user.id,
        email=user.email,
        username=user.username,
        full_name=user.full_name,
        role=request.state.role,
        active_tenant_id=request.state.tenant_id,
        tenants=tenants,
    )


@router.get("/tenants", response_model=list[TenantSummary])
async def get_user_tenants(
    request: Request,
    user_id: AuthenticatedUser,
) -> list[TenantSummary]:
    return await list_user_tenants(_session_factory(request), user_id=user_id)


@router.post("/tenants/select", response_model=TenantSummary)
async def select_tenant(
    body: SelectTenantRequest,
    request: Request,
    response: Response,
    user_id: AuthenticatedUser,
) -> TenantSummary:
    settings = _settings(request)
    _check_origin(request, settings)
    await _issue_access_token(
        request,
        response,
        user_id,
        auth_method="tenant_switch",
        settings=settings,
        tenant_id=body.tenant_id,
    )
    async with _session_factory(request)() as session:
        selected = await session.scalar(
            select(UserTenantAccess).where(
                UserTenantAccess.user_id == user_id,
                UserTenantAccess.tenant_id == body.tenant_id,
            )
        )
        tenant = await session.get(Tenant, body.tenant_id)
    if selected is None or tenant is None:
        raise AuthorizationError("User has no access to the selected tenant")
    return TenantSummary(
        id=tenant.id,
        name=tenant.name,
        domain=tenant.domain,
        role=selected.role,
    )


@router.post("/tenants", response_model=TenantSummary, status_code=201)
async def create_tenant(
    body: CreateTenantRequest,
    request: Request,
    owner_id: Annotated[UUID, Depends(require_role("OWNER"))],
) -> TenantSummary:
    return await create_tenant_for_owner(
        _session_factory(request),
        owner_id=owner_id,
        name=body.name,
        domain=body.domain,
    )


@router.get("/users", response_model=list[UserSummary])
async def get_tenant_users(
    request: Request,
    user_id: Annotated[UUID, Depends(require_role("OWNER", "ADMIN"))],
) -> list[UserSummary]:
    return await list_tenant_users(
        _session_factory(request),
        tenant_id=request.state.tenant_id,
    )


@router.post("/users/invite", response_model=InvitedUserCredentials, status_code=201)
async def invite_user(
    body: InviteUserRequest,
    request: Request,
    user_id: Annotated[UUID, Depends(require_role("OWNER", "ADMIN"))],
) -> InvitedUserCredentials:
    if body.tenant_id != request.state.tenant_id:
        raise AuthorizationError("Select the target tenant before inviting a user")
    return await invite_tenant_user(
        _session_factory(request),
        email=body.email,
        role=body.role,
        tenant_id=body.tenant_id,
    )


@router.patch("/users/{target_user_id}/role")
async def update_user_role(
    target_user_id: UUID,
    body: UpdateTenantUserRoleRequest,
    request: Request,
    actor_user_id: Annotated[UUID, Depends(require_role("OWNER", "ADMIN"))],
) -> dict[str, str]:
    role = await update_tenant_user_role(
        _session_factory(request),
        actor_user_id=actor_user_id,
        user_id=target_user_id,
        tenant_id=request.state.tenant_id,
        role=body.role,
    )
    return {"user_id": str(target_user_id), "role": role.value}


@router.delete("/users/{target_user_id}", status_code=204)
async def revoke_user_access(
    target_user_id: UUID,
    request: Request,
    actor_user_id: Annotated[UUID, Depends(require_role("OWNER", "ADMIN"))],
) -> Response:
    await revoke_tenant_user_access(
        _session_factory(request),
        actor_user_id=actor_user_id,
        user_id=target_user_id,
        tenant_id=request.state.tenant_id,
    )
    return Response(status_code=204)


@router.post("/webauthn/register-for-user")
async def register_passkey_for_user(
    request: Request,
    response: Response,
    body: WebAuthnRequest,
    owner_id: Annotated[UUID, Depends(require_role("OWNER"))],
) -> dict[str, Any]:
    target_user_id = body.target_user_id
    if target_user_id is None:
        raise HTTPException(status_code=422, detail="target_user_id is required")
    session_factory = _session_factory(request)
    settings = _settings(request)
    async with session_factory() as session:
        target = await session.scalar(
            select(User)
            .join(UserTenantAccess, UserTenantAccess.user_id == User.id)
            .where(
                User.id == target_user_id,
                User.is_active.is_(True),
                UserTenantAccess.tenant_id == request.state.tenant_id,
            )
        )
        if target is None:
            raise AuthenticationError("Target user does not belong to the selected tenant")

    if body.credential is None:
        async with session_factory() as session:
            credentials = await list_user_credentials(session, target_user_id)
            options_json, challenge = create_registration_options(
                target,
                credentials,
                settings,
            )
        await _store_flow(
            request,
            response,
            purpose="registration_for_user",
            challenge=challenge,
            user_id=str(target_user_id),
            actor_user_id=str(owner_id),
        )
        return {"stage": "options", "options": json.loads(options_json)}

    flow = await _take_flow(request, response, "registration_for_user")
    if (
        flow.get("user_id") != str(target_user_id)
        or flow.get("actor_user_id") != str(owner_id)
        or not isinstance(flow.get("challenge"), str)
    ):
        raise AuthenticationError("Passkey registration does not match this owner session")
    try:
        async with session_factory() as session:
            target = await session.scalar(
                select(User)
                .join(UserTenantAccess, UserTenantAccess.user_id == User.id)
                .where(
                    User.id == target_user_id,
                    User.is_active.is_(True),
                    UserTenantAccess.tenant_id == request.state.tenant_id,
                )
            )
            if target is None:
                raise AuthenticationError("Target user is no longer active in this tenant")
            credential = await save_registration(
                session,
                user=target,
                credential=body.credential,
                challenge=flow["challenge"],
                device_name=body.device_name,
                settings=settings,
            )
    except WebAuthnException as exc:
        raise AuthenticationError("Passkey registration could not be verified") from exc
    return {"stage": "registered", "credential_id": str(credential.id)}
