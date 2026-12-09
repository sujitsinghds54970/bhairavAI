from types import SimpleNamespace
from uuid import uuid4

import pytest

from src.core.exceptions import AuthenticationError
from src.core.rbac import UserRole
from src.services import auth_service, owner_service


class _Transaction:
    async def __aenter__(self) -> None:
        return None

    async def __aexit__(self, *_args: object) -> None:
        return None


class _Session:
    def __init__(self, user: SimpleNamespace) -> None:
        self.user = user

    async def __aenter__(self) -> "_Session":
        return self

    async def __aexit__(self, *_args: object) -> None:
        return None

    def begin(self) -> _Transaction:
        return _Transaction()

    async def get(self, _model: object, _user_id: object) -> SimpleNamespace:
        return self.user

    async def flush(self) -> None:
        return None


class _SessionFactory:
    def __init__(self, user: SimpleNamespace) -> None:
        self.session = _Session(user)

    def __call__(self) -> _Session:
        return self.session


@pytest.mark.asyncio
async def test_owner_profile_update_normalizes_email_and_username() -> None:
    user = SimpleNamespace(
        email="old@example.test",
        username=None,
        role=UserRole.OWNER,
        is_active=True,
    )

    updated = await owner_service.update_owner_profile(
        _SessionFactory(user),  # type: ignore[arg-type]
        uuid4(),
        email=" Owner@Example.Test ",
        username="BhAiraV",
    )

    assert updated.email == "owner@example.test"
    assert updated.username == "bhairav"


@pytest.mark.asyncio
async def test_owner_password_change_checks_current_password_before_hashing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user = SimpleNamespace(
        role=UserRole.OWNER,
        is_active=True,
        password_hash="old-hash",
    )
    verified: list[tuple[str, str]] = []
    hashed: list[str] = []

    async def verify(password: str, password_hash: str) -> bool:
        verified.append((password, password_hash))
        return password == "current password"

    async def hash_password(password: str) -> str:
        hashed.append(password)
        return "new-argon2-hash"

    monkeypatch.setattr(owner_service, "verify_password", verify)
    monkeypatch.setattr(owner_service, "hash_password", hash_password)
    factory = _SessionFactory(user)

    with pytest.raises(AuthenticationError, match="Current password"):
        await owner_service.change_owner_password(
            factory,  # type: ignore[arg-type]
            uuid4(),
            current_password="wrong password",
            new_password="a sufficiently long password",
        )
    assert hashed == []

    await owner_service.change_owner_password(
        factory,  # type: ignore[arg-type]
        uuid4(),
        current_password="current password",
        new_password="a sufficiently long password",
    )

    assert verified == [
        ("wrong password", "old-hash"),
        ("current password", "old-hash"),
    ]
    assert hashed == ["a sufficiently long password"]
    assert user.password_hash == "new-argon2-hash"


@pytest.mark.asyncio
async def test_password_helpers_use_argon2_hashes() -> None:
    password = "a strong owner password"

    password_hash = await auth_service.hash_password(password)

    assert password_hash.startswith("$argon2")
    assert await auth_service.verify_password(password, password_hash)
    assert not await auth_service.verify_password("not the password", password_hash)
