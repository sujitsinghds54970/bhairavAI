import pytest

from src.services.public_limits import (
    PublicQuotaExceeded,
    enforce_public_chat_limit,
    enforce_registered_public_chat_limit,
)


class _Redis:
    def __init__(self) -> None:
        self.counts: dict[str, int] = {}
        self.expiries: dict[str, int] = {}

    async def incr(self, key: str) -> int:
        self.counts[key] = self.counts.get(key, 0) + 1
        return self.counts[key]

    async def expire(self, key: str, seconds: int) -> bool:
        self.expiries[key] = seconds
        return True


@pytest.mark.asyncio
async def test_registered_public_accounts_get_100_chats_per_utc_day() -> None:
    redis = _Redis()

    for _ in range(100):
        await enforce_registered_public_chat_limit(redis, "member-123")  # type: ignore[arg-type]

    with pytest.raises(PublicQuotaExceeded, match="100 chats per day"):
        await enforce_registered_public_chat_limit(redis, "member-123")  # type: ignore[arg-type]

    key = next(iter(redis.counts))
    assert key.startswith("public:chat:registered:member-123:")
    assert 0 < redis.expiries[key] <= 24 * 60 * 60


@pytest.mark.asyncio
async def test_anonymous_public_chat_retains_hourly_limit() -> None:
    redis = _Redis()

    for _ in range(5):
        await enforce_public_chat_limit(redis, "ip:127.0.0.1")  # type: ignore[arg-type]

    with pytest.raises(PublicQuotaExceeded, match="5 chats per hour"):
        await enforce_public_chat_limit(redis, "ip:127.0.0.1")  # type: ignore[arg-type]

    key = next(iter(redis.counts))
    assert redis.expiries[key] == 60 * 60
