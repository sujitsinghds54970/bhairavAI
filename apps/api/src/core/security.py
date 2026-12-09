from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from typing import Any

from jose import JWTError, jwt

from src.core.config import Settings, get_settings
from src.core.exceptions import AuthenticationError


def create_access_token(
    subject: str,
    expires_delta: timedelta | None = None,
    claims: Mapping[str, Any] | None = None,
    settings: Settings | None = None,
) -> str:
    if not subject.strip():
        raise ValueError("Token subject must not be empty")

    active_settings = settings or get_settings()
    now = datetime.now(UTC)
    payload: dict[str, Any] = dict(claims or {})
    reserved_claims = {"sub", "iat", "exp"}
    if reserved_claims.intersection(payload):
        raise ValueError("Additional claims cannot override reserved JWT claims")

    payload.update(
        {
            "sub": subject,
            "iat": now,
            "exp": now
            + (expires_delta or timedelta(minutes=active_settings.access_token_expire_minutes)),
        }
    )
    return jwt.encode(payload, active_settings.jwt_secret, algorithm=active_settings.jwt_algorithm)


def verify_access_token(
    token: str,
    settings: Settings | None = None,
) -> dict[str, Any]:
    active_settings = settings or get_settings()
    try:
        payload = jwt.decode(
            token,
            active_settings.jwt_secret,
            algorithms=[active_settings.jwt_algorithm],
            options={"require_sub": True, "require_exp": True},
        )
    except JWTError as exc:
        raise AuthenticationError("Invalid or expired access token") from exc

    if not isinstance(payload.get("sub"), str) or not payload["sub"].strip():
        raise AuthenticationError("Access token has no valid subject")
    return payload
