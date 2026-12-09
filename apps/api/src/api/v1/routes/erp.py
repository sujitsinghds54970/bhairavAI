import base64
import json
import re
from typing import Annotated
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator
from redis.exceptions import RedisError

from src.api.dependencies import (
    get_current_tenant,
    get_current_user,
    require_personal_deployment,
    require_private_tenant_user,
    require_role,
)
from src.core.logging import get_logger
from src.services.erp_service import (
    ErpOAuthResponseError,
    ErpRequestError,
    ErpService,
    ErpTokenUnavailableError,
)

router = APIRouter(
    dependencies=[
        Depends(get_current_tenant),
        Depends(require_private_tenant_user),
        Depends(require_personal_deployment),
        Depends(require_role("OWNER", "ADMIN", "MANAGER")),
    ]
)
logger = get_logger(__name__)
AuthenticatedUser = Annotated[UUID, Depends(get_current_user)]
AdminUser = Annotated[UUID, Depends(require_role("OWNER", "ADMIN"))]


class ErpTokenRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    token: SecretStr = Field(min_length=1, max_length=8_192)

    @field_validator("token")
    @classmethod
    def validate_token(cls, value: SecretStr) -> SecretStr:
        token = value.get_secret_value().strip()
        if token[:7].casefold() == "bearer ":
            token = token[7:].strip()
        if not token:
            raise ValueError("ERP token must not be empty.")
        if "." in token:
            parts = token.split(".")
            if (
                len(parts) != 3
                or any(
                    not part or re.fullmatch(r"[A-Za-z0-9_-]+", part) is None
                    for part in parts
                )
            ):
                raise ValueError(
                    "ERP token must be a valid compact JWT or a non-empty opaque token."
                )
            try:
                header_payload = [
                    json.loads(
                        base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)).decode("utf-8")
                    )
                    for part in parts[:2]
                ]
            except ValueError as exc:
                raise ValueError(
                    "ERP token must be a valid compact JWT or a non-empty opaque token."
                ) from exc
            if any(not isinstance(segment, dict) for segment in header_payload):
                raise ValueError(
                    "ERP token must be a valid compact JWT or a non-empty opaque token."
                )
        return SecretStr(token)


class ErpCredentialsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    client_id: SecretStr = Field(min_length=1, max_length=1_024)
    client_secret: SecretStr = Field(min_length=1, max_length=8_192)

    @field_validator("client_id")
    @classmethod
    def validate_client_id(cls, value: SecretStr) -> SecretStr:
        normalized = value.get_secret_value().strip()
        if not normalized:
            raise ValueError("ERP Client ID must not be blank.")
        return SecretStr(normalized)

    @field_validator("client_secret")
    @classmethod
    def validate_client_secret(cls, value: SecretStr) -> SecretStr:
        if not value.get_secret_value().strip():
            raise ValueError("ERP Client Secret must not be blank.")
        return value


@router.post("/token")
async def connect_erp_token(
    body: ErpTokenRequest,
    request: Request,
    user_id: AdminUser,
) -> dict[str, str]:
    token = body.token.get_secret_value()
    tenant_id = request.state.tenant_id
    logger.info(
        "erp_token_save_requested",
        method=request.method,
        path=request.url.path,
        tenant_id=str(tenant_id),
        user_id=str(user_id),
        token_length=len(token),
    )
    service = ErpService(request.app.state.redis, request.app.state.settings)
    try:
        await service.save_token(tenant_id, token)
    except RedisError as exc:
        logger.exception(
            "erp_token_save_failed",
            tenant_id=str(tenant_id),
            user_id=str(user_id),
            error_type=type(exc).__name__,
        )
        raise HTTPException(
            status_code=503,
            detail="Could not securely save the ERP token. Check Redis connectivity and try again.",
        ) from exc
    logger.info("erp_token_save_succeeded", tenant_id=str(tenant_id), user_id=str(user_id))
    return {"status": "connected"}


@router.post("/credentials")
@router.post("/connect")
async def connect_erp_credentials(
    body: ErpCredentialsRequest,
    request: Request,
    user_id: AdminUser,
) -> dict[str, int | str | bool]:
    service = ErpService(request.app.state.redis, request.app.state.settings)
    try:
        return await service.save_credentials(
            request.state.tenant_id,
            body.client_id.get_secret_value().strip(),
            body.client_secret.get_secret_value(),
        )
    except ErpTokenUnavailableError as exc:
        raise HTTPException(
            status_code=400,
            detail=f"ERP connection failed: {str(exc)}",
        ) from exc
    except ErpOAuthResponseError as exc:
        logger.error(
            "erp_oauth_response_failed",
            tenant_id=str(request.state.tenant_id),
            user_id=str(user_id),
            status_code=exc.status_code,
            tried_urls=exc.tried_urls,
            response_body=exc.response_body,
        )
        if exc.status_code == 404:
            tried = ", ".join(exc.tried_urls)
            raise HTTPException(
                status_code=400,
                detail=f"ERP connection failed: ERP token endpoint not found. Tried: [{tried}]. "
                "Please verify the ERP API path.",
            ) from exc
        if exc.status_code == 401:
            raise HTTPException(
                status_code=400,
                detail="ERP connection failed: Invalid client credentials. "
                "Check client_id and client_secret in ERP settings.",
            ) from exc
        raise HTTPException(
            status_code=400,
            detail=f"ERP connection failed: {str(exc)}",
        ) from exc
    except (RedisError, httpx.HTTPError, ErpRequestError) as exc:
        logger.exception(
            "erp_credentials_connection_failed",
            tenant_id=str(request.state.tenant_id),
            user_id=str(user_id),
            error_type=type(exc).__name__,
        )
        raise HTTPException(
            status_code=400,
            detail=(
                "ERP connection failed: "
                f"{str(exc) or 'Could not connect to ERP using those credentials.'}"
            ),
        ) from exc


@router.post("/refresh")
async def refresh_erp_token(
    request: Request,
    _user_id: AdminUser,
) -> dict[str, int | str | bool]:
    service = ErpService(request.app.state.redis, request.app.state.settings)
    try:
        return await service.refresh_credentials_token(request.state.tenant_id)
    except ErpTokenUnavailableError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    except (RedisError, httpx.HTTPError, ErpRequestError) as exc:
        logger.exception(
            "erp_manual_refresh_failed",
            tenant_id=str(request.state.tenant_id),
            error_type=type(exc).__name__,
        )
        raise HTTPException(status_code=502, detail="ERP token refresh failed.") from exc


@router.get("/status")
async def get_erp_status(
    request: Request,
    _user_id: AuthenticatedUser,
) -> dict[str, int | str | bool]:
    service = ErpService(request.app.state.redis, request.app.state.settings)
    return await service.status(request.state.tenant_id)
