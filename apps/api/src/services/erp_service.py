import asyncio
import base64
import hashlib
import json
from typing import Any
from urllib.parse import urljoin
from uuid import UUID

import httpx
from cryptography.fernet import Fernet, InvalidToken
from redis.asyncio import Redis
from redis.exceptions import RedisError

from src.core.config import Settings
from src.core.logging import get_logger

ERP_TOKEN_TTL_SECONDS = 3_600
ERP_TOKEN_EXPIRED_MESSAGE = (
    "ERP session expired. Please reconnect your ERP account in settings."
)
logger = get_logger(__name__)


class ErpTokenUnavailableError(Exception):
    pass


class ErpRequestError(Exception):
    pass


class ErpOAuthResponseError(ErpRequestError):
    def __init__(
        self,
        status_code: int,
        message: str,
        *,
        tried_urls: list[str] | None = None,
        response_body: str = "",
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.tried_urls = tried_urls or []
        self.response_body = response_body


class ErpAccessDeniedError(ErpRequestError):
    MESSAGE = (
        "ERP returned 403 Forbidden. Check the token's required scope and endpoint permissions."
    )


class ErpService:
    def __init__(self, redis: Redis, settings: Settings) -> None:
        self._redis = redis
        self._settings = settings

    @staticmethod
    def token_key(tenant_id: UUID) -> str:
        return f"erp:access_token:{tenant_id}"

    @staticmethod
    def refresh_token_key(tenant_id: UUID) -> str:
        return f"erp:refresh_token:{tenant_id}"

    @staticmethod
    def credentials_key(tenant_id: UUID) -> str:
        return f"erp:credentials:{tenant_id}"

    def _cipher(self) -> Fernet:
        key_material = hashlib.sha256(
            b"bhairav/erp-token/v1\x00" + self._settings.jwt_secret.encode("utf-8")
        ).digest()
        return Fernet(base64.urlsafe_b64encode(key_material))

    async def save_token(self, tenant_id: UUID, token: str) -> None:
        encrypted = self._cipher().encrypt(token.encode("utf-8")).decode("ascii")
        try:
            await self._redis.set(
                self.token_key(tenant_id),
                encrypted,
                ex=ERP_TOKEN_TTL_SECONDS,
            )
            await self._redis.delete(f"tenant:{tenant_id}:erp_token")
        except RedisError as exc:
            logger.exception(
                "erp_token_redis_write_failed",
                tenant_id=str(tenant_id),
                error_type=type(exc).__name__,
            )
            raise

    async def save_credentials(
        self,
        tenant_id: UUID,
        client_id: str,
        client_secret: str,
    ) -> dict[str, int | str | bool]:
        payload = json.dumps({"client_id": client_id, "client_secret": client_secret})
        encrypted = self._cipher().encrypt(payload.encode("utf-8")).decode("ascii")
        await self._redis.set(self.credentials_key(tenant_id), encrypted)
        await self._redis.delete(self.token_key(tenant_id), self.refresh_token_key(tenant_id))
        await self._renew_credentials_token(tenant_id)
        return await self.status(tenant_id)

    async def _decrypt_value(self, value: str | bytes) -> str:
        if isinstance(value, bytes):
            value = value.decode("ascii")
        return self._cipher().decrypt(value.encode("ascii")).decode("utf-8")

    async def _stored_credentials(self, tenant_id: UUID) -> dict[str, str] | None:
        encrypted = await self._redis.get(self.credentials_key(tenant_id))
        if encrypted is None:
            return None
        try:
            value = json.loads(await self._decrypt_value(encrypted))
        except (InvalidToken, UnicodeDecodeError, ValueError, json.JSONDecodeError):
            await self._redis.delete(self.credentials_key(tenant_id))
            logger.warning("erp_credentials_store_invalid", tenant_id=str(tenant_id))
            return None
        if (
            not isinstance(value, dict)
            or not isinstance(value.get("client_id"), str)
            or not isinstance(value.get("client_secret"), str)
        ):
            await self._redis.delete(self.credentials_key(tenant_id))
            return None
        return {"client_id": value["client_id"], "client_secret": value["client_secret"]}

    async def _store_oauth_tokens(
        self,
        tenant_id: UUID,
        payload: dict[str, Any],
    ) -> None:
        access_token = payload.get("access_token")
        expires_in = payload.get("expires_in")
        refresh_token = payload.get("refresh_token")
        if (
            not isinstance(access_token, str)
            or not access_token
            or not isinstance(expires_in, int)
            or isinstance(expires_in, bool)
            or expires_in <= 0
        ):
            raise ErpRequestError("ERP OAuth endpoint returned an invalid token response.")
        ttl = max(1, expires_in - 60)
        encrypted_token = self._cipher().encrypt(access_token.encode("utf-8")).decode("ascii")
        await self._redis.set(self.token_key(tenant_id), encrypted_token, ex=ttl)
        if isinstance(refresh_token, str) and refresh_token:
            encrypted_refresh = self._cipher().encrypt(refresh_token.encode("utf-8")).decode(
                "ascii"
            )
            await self._redis.set(
                self.refresh_token_key(tenant_id),
                encrypted_refresh,
                ex=ttl,
            )
        else:
            await self._redis.delete(self.refresh_token_key(tenant_id))

    async def _renew_credentials_token(self, tenant_id: UUID) -> str:
        credentials = await self._stored_credentials(tenant_id)
        if credentials is None:
            raise ErpTokenUnavailableError(ERP_TOKEN_EXPIRED_MESSAGE)
        base_url = self._settings.erp_api_base_url.rstrip("/")
        if not base_url:
            raise RuntimeError("ERP_API_BASE_URL is not configured.")
        refresh_token = await self._redis.get(self.refresh_token_key(tenant_id))
        if refresh_token is not None:
            try:
                refresh_value = await self._decrypt_value(refresh_token)
            except (InvalidToken, UnicodeDecodeError, ValueError):
                await self._redis.delete(self.refresh_token_key(tenant_id))
                refresh_value = ""
            if refresh_value:
                refreshed = await self._oauth_request(
                    base_url,
                    self._settings.erp_oauth_refresh_path,
                    {"grant_type": "refresh_token", "refresh_token": refresh_value},
                )
                if refreshed is not None:
                    await self._store_oauth_tokens(tenant_id, refreshed)
                    return str(refreshed["access_token"])
        payload = await self._oauth_request(
            base_url,
            self._settings.erp_token_endpoint or self._settings.erp_oauth_token_path,
            {
                "grant_type": "client_credentials",
                "client_id": credentials["client_id"],
                "client_secret": credentials["client_secret"],
            },
        )
        if payload is None:
            raise ErpTokenUnavailableError(ERP_TOKEN_EXPIRED_MESSAGE)
        await self._store_oauth_tokens(tenant_id, payload)
        return str(payload["access_token"])

    async def refresh_credentials_token(self, tenant_id: UUID) -> dict[str, int | str | bool]:
        if await self._stored_credentials(tenant_id) is None:
            raise ErpTokenUnavailableError(ERP_TOKEN_EXPIRED_MESSAGE)
        await self._redis.delete(self.token_key(tenant_id))
        await self._renew_credentials_token(tenant_id)
        return await self.status(tenant_id)

    async def _oauth_request(
        self,
        base_url: str,
        path: str,
        data: dict[str, str],
    ) -> dict[str, Any] | None:
        fallback_paths = (
            path,
            "/oauth/token",
            "/api/oauth/token",
            "/api/ai/oauth/token",
        )
        candidates: list[str] = []
        for candidate_path in fallback_paths:
            url = urljoin(f"{base_url.rstrip('/')}/", candidate_path.lstrip("/"))
            if url not in candidates:
                candidates.append(url)

        async with httpx.AsyncClient(
            timeout=httpx.Timeout(15.0, connect=5.0),
            follow_redirects=False,
        ) as client:
            for url in candidates:
                for attempt in range(3):
                    try:
                        response = await client.post(
                            url,
                            data=data,
                            headers={
                                "Accept": "application/json",
                                "Content-Type": "application/x-www-form-urlencoded",
                            },
                        )
                    except httpx.HTTPError:
                        if attempt < 2:
                            await asyncio.sleep(0.25 * (2**attempt))
                            continue
                        raise
                    if response.status_code == 404 and url != candidates[-1]:
                        break
                    if response.status_code == 401:
                        message = self._response_error_message(
                            response,
                            "ERP rejected the OAuth credentials (HTTP 401).",
                        )
                        raise ErpOAuthResponseError(
                            401,
                            message,
                            tried_urls=candidates[: candidates.index(url) + 1],
                            response_body=self._safe_response_body(response),
                        )
                    if response.status_code != 429 and response.status_code < 500:
                        break
                    if attempt < 2:
                        await asyncio.sleep(0.25 * (2**attempt))
                if response.status_code == 404:
                    continue
                if response.status_code >= 400:
                    self._raise_for_response_error(response)
                break

        if response.status_code == 404:
            raise ErpOAuthResponseError(
                404,
                "ERP token endpoint not found.",
                tried_urls=candidates,
                response_body=self._safe_response_body(response),
            )

        logger.info(
            "erp_oauth_endpoint_succeeded",
            url=url,
            status_code=response.status_code,
        )
        try:
            payload = response.json()
        except ValueError as exc:
            raise ErpRequestError("ERP OAuth endpoint returned invalid JSON.") from exc
        if not isinstance(payload, dict):
            raise ErpRequestError("ERP OAuth endpoint returned an unsupported payload.")
        return payload

    async def _send_request(
        self,
        tenant_id: UUID,
        method: str,
        url: str,
        *,
        params: dict[str, str] | None = None,
        json_body: dict[str, Any] | None = None,
    ) -> httpx.Response:
        token = await self.get_token(tenant_id)
        if token is None:
            raise ErpTokenUnavailableError(ERP_TOKEN_EXPIRED_MESSAGE)
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(15.0, connect=5.0),
            follow_redirects=False,
        ) as client:
            response = await self._request_with_retry(
                client,
                method,
                url,
                token,
                params=params,
                json_body=json_body,
            )
            if response.status_code == 401 and await self._stored_credentials(tenant_id):
                await self._redis.delete(self.token_key(tenant_id))
                token = await self._renew_credentials_token(tenant_id)
                response = await self._request_with_retry(
                    client,
                    method,
                    url,
                    token,
                    params=params,
                    json_body=json_body,
                )
        return response

    @staticmethod
    async def _request_with_retry(
        client: httpx.AsyncClient,
        method: str,
        url: str,
        token: str,
        *,
        params: dict[str, str] | None = None,
        json_body: dict[str, Any] | None = None,
    ) -> httpx.Response:
        for attempt in range(3):
            try:
                response = await client.request(
                    method,
                    url,
                    headers={
                        "Authorization": "Bearer " + token,
                        "X-AI-Access-Token": token,
                        "X-API-Token": token,
                        "Accept": "application/json",
                    },
                    params=params,
                    json=json_body,
                )
            except httpx.HTTPError:
                raise
            if response.status_code != 429 and response.status_code < 500:
                return response
            if attempt < 2:
                await asyncio.sleep(0.25 * (2**attempt))
        return response

    async def get_token(self, tenant_id: UUID) -> str | None:
        key = self.token_key(tenant_id)
        attempted_keys = [
            key,
            f"tenant:{tenant_id}:erp_token",
            f"erp_token:{tenant_id}",
        ]
        ttl = await self._redis.ttl(key)
        if ttl <= 0:
            for legacy_key in attempted_keys[1:]:
                legacy_ttl = await self._redis.ttl(legacy_key)
                legacy_value = await self._redis.get(legacy_key)
                if legacy_value is not None:
                    try:
                        legacy_token = await self._decrypt_value(legacy_value)
                    except (InvalidToken, UnicodeDecodeError, ValueError):
                        logger.warning(
                            "erp_token_fallback_invalid",
                            tenant_id=str(tenant_id),
                            attempted_key=legacy_key,
                            key_exists=True,
                        )
                        continue
                    normalized_ttl = legacy_ttl if legacy_ttl > 0 else ERP_TOKEN_TTL_SECONDS
                    stored_legacy = (
                        legacy_value.decode("ascii")
                        if isinstance(legacy_value, bytes)
                        else str(legacy_value)
                    )
                    await self._redis.set(key, stored_legacy, ex=normalized_ttl)
                    await self._redis.delete(legacy_key)
                    logger.info(
                        "erp_token_fallback_restored",
                        tenant_id=str(tenant_id),
                        attempted_key=legacy_key,
                        primary_key=key,
                    )
                    return legacy_token
                if legacy_ttl == -1:
                    await self._redis.delete(legacy_key)
        if ttl >= 60:
            encrypted = await self._redis.get(key)
            if encrypted is not None:
                try:
                    token = await self._decrypt_value(encrypted)
                    logger.info(
                        "erp_token_lookup",
                        tenant_id=str(tenant_id),
                        key=key,
                        token_found=bool(token),
                        token_length=len(token),
                        ttl=ttl,
                    )
                    return token
                except (InvalidToken, UnicodeDecodeError, ValueError):
                    await self._redis.delete(key)
                    logger.warning("erp_token_store_invalid", tenant_id=str(tenant_id))
                    logger.warning(
                        "erp_token_missing",
                        tenant_id=str(tenant_id),
                        attempted_key=key,
                        attempted_keys=attempted_keys,
                        key_exists=True,
                    )
        elif ttl == -1:
            await self._redis.delete(key)
        credentials = await self._stored_credentials(tenant_id)
        if credentials is not None:
            return await self._renew_credentials_token(tenant_id)
        logger.warning(
            "erp_token_missing",
            tenant_id=str(tenant_id),
            attempted_key=key,
            attempted_keys=attempted_keys,
            key_exists=False,
        )
        logger.info(
            "erp_token_lookup",
            tenant_id=str(tenant_id),
            key=key,
            token_found=False,
            token_length=0,
            ttl=await self._redis.ttl(key),
        )
        return None

    async def status(self, tenant_id: UUID) -> dict[str, int | str | bool]:
        key = self.token_key(tenant_id)
        ttl = await self._redis.ttl(key)
        if ttl <= 0 and await self._redis.ttl(f"tenant:{tenant_id}:erp_token") > 0:
            await self.get_token(tenant_id)
            ttl = await self._redis.ttl(key)
        if ttl < 60 and await self._stored_credentials(tenant_id) is not None:
            await self.get_token(tenant_id)
            ttl = await self._redis.ttl(key)
        if ttl <= 0:
            if ttl == -1:
                await self._redis.delete(key)
            return {"status": "disconnected", "connected": False, "expires_in": 0}
        if await self.get_token(tenant_id) is None:
            return {"status": "disconnected", "connected": False, "expires_in": 0}
        return {"status": "connected", "connected": True, "expires_in": ttl}

    @staticmethod
    def _response_error_message(response: httpx.Response, fallback: str) -> str:
        try:
            payload = json.loads(response.text)
        except (json.JSONDecodeError, TypeError):
            payload = None
        if isinstance(payload, dict):
            for key in ("message", "detail"):
                message = payload.get(key)
                if isinstance(message, str) and message.strip():
                    return message
        if response.text.strip():
            return response.text.strip()[:2_000]
        return fallback

    @staticmethod
    def _safe_response_body(response: httpx.Response) -> str:
        try:
            payload = response.json()
        except (AttributeError, ValueError):
            response_text = getattr(response, "text", "")
            try:
                payload = json.loads(response_text)
            except (json.JSONDecodeError, TypeError):
                return f"<non-JSON response body, {len(response_text)} characters>"

        sensitive_key_parts = (
            "address",
            "authorization",
            "dob",
            "email",
            "mobile",
            "name",
            "phone",
            "token",
        )

        def redact(value: Any) -> Any:
            if isinstance(value, dict):
                return {
                    key: (
                        "[REDACTED]"
                        if any(
                            sensitive_part in key.casefold().replace("_", "").replace("-", "")
                            for sensitive_part in sensitive_key_parts
                        )
                        else redact(item)
                    )
                    for key, item in value.items()
                }
            if isinstance(value, list):
                return [redact(item) for item in value]
            return value

        return json.dumps(redact(payload), ensure_ascii=True, default=str)[:2_000]

    def _log_response(self, response: httpx.Response, url: str, method: str) -> None:
        logger.info(
            "erp_response",
            url=url,
            method=method,
            status=response.status_code,
            response_body=self._safe_response_body(response),
        )

    async def _handle_unauthorized(
        self,
        tenant_id: UUID,
        endpoint: str,
        *,
        session_factory: Any | None,
        actor_user_id: UUID | None,
    ) -> None:
        await self._redis.delete(self.token_key(tenant_id))
        if session_factory is not None:
            from src.services.notification_service import create_notification

            await create_notification(
                session_factory,
                tenant_id=tenant_id,
                category="erp_authentication",
                severity="high",
                title="ERP Token Expired",
                message="ERP Token Expired. Please paste a new token.",
                details={"endpoint": endpoint},
                actor_user_id=actor_user_id,
            )
        logger.warning("erp_api_token_rejected", tenant_id=str(tenant_id), endpoint=endpoint)
        raise ErpTokenUnavailableError(ERP_TOKEN_EXPIRED_MESSAGE)

    def _raise_for_response_error(self, response: httpx.Response) -> None:
        if response.status_code == 403:
            message = self._response_error_message(response, ErpAccessDeniedError.MESSAGE)
            logger.error(
                "erp_access_denied",
                status=response.status_code,
                response_body=self._safe_response_body(response),
            )
            raise ErpAccessDeniedError(message)
        if response.status_code == 404:
            message = self._response_error_message(
                response,
                "ERP returned 404 Not Found. Verify the endpoint path and requested resource ID.",
            )
            raise ErpRequestError(message)
        if response.status_code == 400:
            message = self._response_error_message(
                response,
                "ERP rejected the request (HTTP 400). Review the submitted data.",
            )
            raise ErpRequestError(message)
        if response.is_error:
            message = self._response_error_message(
                response,
                f"ERP request failed with HTTP {response.status_code}.",
            )
            raise ErpRequestError(message)

    async def get(
        self,
        tenant_id: UUID,
        endpoint: str,
        *,
        session_factory: Any | None = None,
        actor_user_id: UUID | None = None,
        params: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        base_url = self._settings.erp_api_base_url.rstrip("/")
        if not base_url:
            raise RuntimeError("ERP_API_BASE_URL is not configured.")
        endpoint_paths = {
            "patient-insights": self._settings.erp_patient_insights_path,
            "patients": self._settings.erp_patient_records_path,
            "financials": self._settings.erp_business_growth_path,
            "staff": self._settings.erp_staff_attendance_path,
            "outlets": self._settings.erp_outlet_performance_path,
            "inventory-supply-chain": self._settings.erp_inventory_supply_chain_path,
            "compliance-legal": self._settings.erp_compliance_legal_path,
        }
        endpoint_path = endpoint_paths.get(endpoint, f"/{endpoint.lstrip('/')}")
        url = urljoin(f"{base_url}/", endpoint_path)
        try:
            response = await self._send_request(tenant_id, "GET", url, params=params)
        except httpx.HTTPError as exc:
            logger.exception(
                "erp_request_failed",
                url=url,
                headers={"Authorization": "Bearer [REDACTED]", "Accept": "application/json"},
                error_type=type(exc).__name__,
            )
            raise
        self._log_response(response, url, "GET")
        if response.status_code == 403:
            self._raise_for_response_error(response)
            logger.error(
                "erp_access_denied",
                url=url,
                headers={"Authorization": "Bearer [REDACTED]", "Accept": "application/json"},
                response_body=self._safe_response_body(response),
            )
            raise ErpAccessDeniedError(ErpAccessDeniedError.MESSAGE)
        if response.status_code == 401:
            response_body = self._safe_response_body(response)
            logger.error(
                "erp_authentication_failed",
                url=url,
                headers={
                    "Authorization": "Bearer [REDACTED]",
                    "X-AI-Access-Token": "[REDACTED]",
                    "X-API-Token": "[REDACTED]",
                    "Accept": "application/json",
                },
                response_body=response_body,
            )
            await self._redis.delete(self.token_key(tenant_id))
            if await self._stored_credentials(tenant_id):
                try:
                    await self._renew_credentials_token(tenant_id)
                    retry = await self._send_request(
                        tenant_id,
                        "GET",
                        url,
                        params=params,
                    )
                    if retry.status_code != 401:
                        self._log_response(retry, url, "GET")
                        if retry.is_error:
                            self._raise_for_response_error(retry)
                        try:
                            retry_payload = retry.json()
                        except ValueError as exc:
                            raise ErpRequestError(
                                f"ERP endpoint /{endpoint} returned invalid JSON."
                            ) from exc
                        if not isinstance(retry_payload, (dict, list)):
                            raise ErpRequestError(
                                f"ERP endpoint /{endpoint} returned an unsupported payload."
                            )
                        return {"source": "live", "data": retry_payload}
                except (ErpOAuthResponseError, ErpTokenUnavailableError) as retry_exc:
                    raise ErpTokenUnavailableError(
                        ERP_TOKEN_EXPIRED_MESSAGE
                    ) from retry_exc
            if "AI access token required" in response_body:
                raise ErpRequestError(
                    "ERP Gateway requires a custom access token header. "
                    "Please verify the ERP integration contract."
                )
            if session_factory is not None:
                from src.services.notification_service import create_notification

                await create_notification(
                    session_factory,
                    tenant_id=tenant_id,
                    category="erp_authentication",
                    severity="high",
                    title="ERP Token Expired",
                    message="ERP Token Expired. Please paste a new token.",
                    details={"endpoint": endpoint},
                    actor_user_id=actor_user_id,
                )
            logger.warning("erp_api_token_rejected", tenant_id=str(tenant_id), endpoint=endpoint)
            raise ErpTokenUnavailableError(ERP_TOKEN_EXPIRED_MESSAGE)
        self._raise_for_response_error(response)
        if response.is_error:
            logger.error(
                "erp_http_error",
                url=url,
                status=response.status_code,
                headers={"Authorization": "Bearer [REDACTED]", "Accept": "application/json"},
                response_body=self._safe_response_body(response),
            )
        try:
            payload = response.json()
        except ValueError as exc:
            raise ErpRequestError(f"ERP endpoint /{endpoint} returned invalid JSON.") from exc
        if not isinstance(payload, (dict, list)):
            raise ErpRequestError(f"ERP endpoint /{endpoint} returned an unsupported payload.")
        return {"source": "live", "data": payload}

    async def create_branch(
        self,
        tenant_id: UUID,
        *,
        branch_name: str,
        city: str,
        address: str,
        session_factory: Any | None = None,
        actor_user_id: UUID | None = None,
    ) -> dict[str, Any]:
        base_url = self._settings.erp_api_base_url.rstrip("/")
        if not base_url:
            raise RuntimeError("ERP_API_BASE_URL is not configured.")
        url = urljoin(f"{base_url}/", self._settings.erp_create_branch_path)
        request_payload = {
            "name": branch_name,
            "city": city,
            "address": address,
        }
        try:
            response = await self._send_request(
                tenant_id,
                "POST",
                url,
                json_body=request_payload,
            )
        except httpx.HTTPError as exc:
            logger.exception(
                "erp_branch_create_request_failed",
                url=url,
                headers={"Authorization": "******", "Accept": "application/json"},
                error_type=type(exc).__name__,
            )
            raise
        self._log_response(response, url, "POST")
        if response.status_code == 401:
            await self._handle_unauthorized(
                tenant_id,
                "create-branch",
                session_factory=session_factory,
                actor_user_id=actor_user_id,
            )
        self._raise_for_response_error(response)
        try:
            result = response.json()
        except ValueError as exc:
            raise ErpRequestError("ERP branch-creation endpoint returned invalid JSON.") from exc
        if not isinstance(result, (dict, list)):
            raise ErpRequestError("ERP branch-creation endpoint returned an unsupported payload.")
        return {"source": "live", "data": result}

    async def add_staff(
        self,
        tenant_id: UUID,
        *,
        name: str,
        role: str,
        branch_id: int,
        phone: str,
        email: str,
    ) -> dict[str, Any]:
        return await self._write(
            tenant_id,
            "POST",
            self._settings.erp_add_staff_path,
            {
                "name": name,
                "role": role,
                "branch_id": branch_id,
                "phone": phone,
                "email": email,
            },
        )

    async def remove_staff(self, tenant_id: UUID, *, staff_id: int) -> dict[str, Any]:
        path = f"{self._settings.erp_remove_staff_path.rstrip('/')}/{staff_id}"
        return await self._write(tenant_id, "DELETE", path)

    async def add_doctor(
        self,
        tenant_id: UUID,
        *,
        name: str,
        specialization: str,
        branch_id: int,
    ) -> dict[str, Any]:
        return await self._write(
            tenant_id,
            "POST",
            self._settings.erp_add_doctor_path,
            {"name": name, "specialization": specialization, "branch_id": branch_id},
        )

    async def _write(
        self,
        tenant_id: UUID,
        method: str,
        path: str,
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        base_url = self._settings.erp_api_base_url.rstrip("/")
        if not base_url:
            raise RuntimeError("ERP_API_BASE_URL is not configured.")
        url = urljoin(f"{base_url}/", path.lstrip("/"))
        response = await self._send_request(
            tenant_id,
            method,
            url,
            json_body=payload,
        )
        self._log_response(response, url, method)
        if response.status_code == 401:
            await self._redis.delete(self.token_key(tenant_id))
            if await self._stored_credentials(tenant_id):
                raise ErpTokenUnavailableError(ERP_TOKEN_EXPIRED_MESSAGE)
            await self._handle_unauthorized(
                tenant_id,
                path,
                session_factory=None,
                actor_user_id=None,
            )
        self._raise_for_response_error(response)
        if response.status_code == 204 or not response.content:
            return {"source": "live", "status": "completed"}
        try:
            result = response.json()
        except ValueError as exc:
            raise ErpRequestError("ERP write endpoint returned invalid JSON.") from exc
        if not isinstance(result, (dict, list)):
            raise ErpRequestError("ERP write endpoint returned an unsupported payload.")
        return {"source": "live", "data": result}
