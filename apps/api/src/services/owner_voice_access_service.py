import asyncio
import hmac
import re
import secrets
import unicodedata
from typing import Any
from uuid import UUID

from passlib.context import CryptContext
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from src.core.exceptions import AuthenticationError, ConflictError
from src.core.logging import get_logger
from src.db.models.owner_voice_access import OwnerVoiceAccessCredential

_PASSWORD_CONTEXT = CryptContext(schemes=["argon2"], deprecated="auto")
_MULTI_SPACE = re.compile(r"\s+")
_NON_WORD = re.compile(r"[^\w\s]", re.UNICODE)
_COMMON_PHRASES = {
    "password",
    "password password",
    "my password",
    "open sesame",
    "let me in",
    "hello bhairav",
}
_WAKE_SENTENCE = "hey bhairav lets get to the work"
_PERMIT_TTL_SECONDS = 300
_MAX_ATTEMPTS = 5
_ATTEMPT_WINDOW_SECONDS = 900
logger = get_logger(__name__)


def normalize_private_sentence(value: str) -> str:
    normalized = unicodedata.normalize("NFKC", value).casefold()
    normalized = _NON_WORD.sub(" ", normalized)
    return _MULTI_SPACE.sub(" ", normalized).strip()


def validate_private_sentence(value: str) -> str:
    normalized = normalize_private_sentence(value)
    words = normalized.split()
    if len(normalized) < 15:
        raise ValueError("Private sentence must contain at least 15 characters.")
    if len(normalized) > 64:
        raise ValueError("Private sentence must not exceed 64 characters.")
    if len(words) < 4:
        raise ValueError("Private sentence must contain at least four words.")
    if normalized in _COMMON_PHRASES:
        raise ValueError("Choose a less common private sentence.")
    if normalized == _WAKE_SENTENCE or "hey bhairav lets get to the work" in normalized:
        raise ValueError("Private sentence must be different from the wake sentence.")
    return normalized


class OwnerVoiceAccessService:
    def __init__(
        self,
        session_factory: async_sessionmaker[Any],
        redis: Redis,
    ) -> None:
        self._session_factory = session_factory
        self._redis = redis

    async def status(self, owner_id: UUID, tenant_id: UUID) -> dict[str, bool | int]:
        async with self._session_factory() as session:
            credential = await session.scalar(
                select(OwnerVoiceAccessCredential).where(
                    OwnerVoiceAccessCredential.user_id == owner_id,
                    OwnerVoiceAccessCredential.tenant_id == tenant_id,
                )
            )
        if credential is None:
            return {"registered": False, "enabled": False, "revision": 0}
        return {
            "registered": True,
            "enabled": credential.enabled,
            "revision": credential.revision,
        }

    async def enroll(
        self,
        owner_id: UUID,
        tenant_id: UUID,
        sentence: str,
        confirmation: str,
    ) -> dict[str, bool | int]:
        normalized = validate_private_sentence(sentence)
        if normalize_private_sentence(confirmation) != normalized:
            raise ConflictError("The private sentence confirmation does not match.")
        sentence_hash = await asyncio.to_thread(_PASSWORD_CONTEXT.hash, normalized)
        async with self._session_factory() as session, session.begin():
            credential = await session.scalar(
                select(OwnerVoiceAccessCredential).where(
                    OwnerVoiceAccessCredential.user_id == owner_id,
                    OwnerVoiceAccessCredential.tenant_id == tenant_id,
                )
            )
            if credential is None:
                credential = OwnerVoiceAccessCredential(
                    user_id=owner_id,
                    tenant_id=tenant_id,
                    sentence_hash=sentence_hash,
                    algorithm="argon2id",
                    algorithm_version=1,
                    enabled=True,
                    revision=1,
                    failed_attempts=0,
                )
                session.add(credential)
                revision = 1
            else:
                credential.sentence_hash = sentence_hash
                credential.algorithm = "argon2id"
                credential.algorithm_version = 1
                credential.enabled = True
                credential.revision += 1
                credential.failed_attempts = 0
                revision = credential.revision
            await session.flush()
        await self._redis.delete(f"voice-access:permit:{tenant_id}:{owner_id}")
        await self._redis.delete(
            f"voice-access:attempts:{tenant_id}:{owner_id}",
            f"voice-access:locked:{tenant_id}:{owner_id}",
        )
        logger.info(
            "owner_voice_access_enrolled",
            user_id=str(owner_id),
            tenant_id=str(tenant_id),
            revision=revision,
        )
        return {"registered": True, "enabled": True, "revision": revision}

    async def verify(
        self,
        owner_id: UUID,
        tenant_id: UUID,
        sentence: str,
    ) -> dict[str, str | bool | int]:
        attempt_key = f"voice-access:attempts:{tenant_id}:{owner_id}"
        lock_key = f"voice-access:locked:{tenant_id}:{owner_id}"
        if await self._redis.exists(lock_key):
            raise AuthenticationError("Private voice verification is temporarily locked.")

        attempts = int(await self._redis.get(attempt_key) or 0)
        if attempts >= _MAX_ATTEMPTS:
            await self._redis.set(lock_key, "1", ex=_ATTEMPT_WINDOW_SECONDS)
            raise AuthenticationError("Private voice verification is temporarily locked.")

        normalized = normalize_private_sentence(sentence)
        async with self._session_factory() as session:
            credential = await session.scalar(
                select(OwnerVoiceAccessCredential).where(
                    OwnerVoiceAccessCredential.user_id == owner_id,
                    OwnerVoiceAccessCredential.tenant_id == tenant_id,
                    OwnerVoiceAccessCredential.enabled.is_(True),
                )
            )
        if credential is None:
            raise AuthenticationError("Private voice verification is not configured.")

        try:
            verified = await asyncio.to_thread(
                _PASSWORD_CONTEXT.verify,
                normalized,
                credential.sentence_hash,
            )
        except (TypeError, ValueError):
            verified = False
        if not verified:
            attempts = await self._redis.incr(attempt_key)
            await self._redis.expire(attempt_key, _ATTEMPT_WINDOW_SECONDS)
            if attempts >= _MAX_ATTEMPTS:
                await self._redis.set(lock_key, "1", ex=_ATTEMPT_WINDOW_SECONDS)
            async with self._session_factory() as session, session.begin():
                credential = await session.scalar(
                    select(OwnerVoiceAccessCredential).where(
                        OwnerVoiceAccessCredential.id == credential.id,
                    )
                )
                if credential is not None:
                    credential.failed_attempts = int(credential.failed_attempts) + 1
            logger.warning(
                "owner_voice_access_verification_failed",
                user_id=str(owner_id),
                tenant_id=str(tenant_id),
                attempt_count=int(attempts),
            )
            raise AuthenticationError("Verification was unsuccessful.")

        await self._redis.delete(attempt_key, lock_key)
        permit_id = secrets.token_urlsafe(32)
        permit_key = f"voice-access:permit:{tenant_id}:{owner_id}"
        await self._redis.set(
            permit_key,
            f"{permit_id}:{credential.revision}",
            ex=_PERMIT_TTL_SECONDS,
        )
        logger.info(
            "owner_voice_access_verified",
            user_id=str(owner_id),
            tenant_id=str(tenant_id),
            revision=credential.revision,
        )
        return {
            "verified": True,
            "permit": permit_id,
            "expires_in": _PERMIT_TTL_SECONDS,
            "revision": credential.revision,
        }

    async def revoke(
        self,
        owner_id: UUID,
        tenant_id: UUID,
    ) -> dict[str, bool]:
        async with self._session_factory() as session, session.begin():
            credential = await session.scalar(
                select(OwnerVoiceAccessCredential).where(
                    OwnerVoiceAccessCredential.user_id == owner_id,
                    OwnerVoiceAccessCredential.tenant_id == tenant_id,
                )
            )
            if credential is not None:
                credential.enabled = False
                credential.revision += 1
        await self._redis.delete(f"voice-access:permit:{tenant_id}:{owner_id}")
        logger.info(
            "owner_voice_access_revoked",
            user_id=str(owner_id),
            tenant_id=str(tenant_id),
        )
        return {"revoked": True}

    async def validate_permit(
        self,
        owner_id: UUID,
        tenant_id: UUID,
        permit: str,
    ) -> bool:
        raw = await self._redis.get(f"voice-access:permit:{tenant_id}:{owner_id}")
        if not isinstance(raw, str):
            return False
        permit_id, separator, revision = raw.partition(":")
        if not separator or not hmac.compare_digest(permit_id, permit):
            return False
        if not revision.isdigit():
            return False
        async with self._session_factory() as session:
            credential = await session.scalar(
                select(OwnerVoiceAccessCredential).where(
                    OwnerVoiceAccessCredential.user_id == owner_id,
                    OwnerVoiceAccessCredential.tenant_id == tenant_id,
                    OwnerVoiceAccessCredential.enabled.is_(True),
                )
            )
        return credential is not None and credential.revision == int(revision)
