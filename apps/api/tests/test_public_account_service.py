from types import SimpleNamespace
from uuid import uuid4

import pytest

from src.core.exceptions import AuthenticationError, AuthorizationError, ConflictError
from src.core.rbac import UserRole
from src.services import auth_service, public_account_service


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
async def test_public_profile_updates_normalize_user_fields() -> None:
    user = SimpleNamespace(
        role=UserRole.MEMBER,
        is_active=True,
        full_name="Old Name",
        email="old@example.test",
        username="old-name",
        phone_number=None,
    )

    updated = await public_account_service.update_public_account_profile(
        _SessionFactory(user),  # type: ignore[arg-type]
        uuid4(),
        full_name=" New Name ",
        email=" Person@Example.Test ",
        username=" PublicUser ",
    )

    assert updated.full_name == "New Name"
    assert updated.email == "person@example.test"
    assert updated.username == "publicuser"


@pytest.mark.asyncio
async def test_public_profile_must_retain_a_sign_in_identifier() -> None:
    user = SimpleNamespace(
        role=UserRole.MEMBER,
        is_active=True,
        full_name="Public User",
        email="user@example.test",
        username=None,
        phone_number=None,
    )

    with pytest.raises(ConflictError, match="Keep at least one"):
        await public_account_service.update_public_account_profile(
            _SessionFactory(user),  # type: ignore[arg-type]
            uuid4(),
            full_name="Public User",
            email=None,
            username=None,
        )


@pytest.mark.asyncio
async def test_public_profile_rejects_owner_accounts() -> None:
    user = SimpleNamespace(role=UserRole.OWNER, is_active=True)

    with pytest.raises(AuthorizationError, match="Public account settings"):
        await public_account_service.get_public_account_profile(
            _SessionFactory(user),  # type: ignore[arg-type]
            uuid4(),
        )


@pytest.mark.asyncio
async def test_public_password_requires_current_password(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user = SimpleNamespace(
        role=UserRole.MEMBER,
        is_active=True,
        password_hash="old-hash",
    )
    hashed: list[str] = []

    async def verify(password: str, password_hash: str) -> bool:
        return password == "correct password" and password_hash == "old-hash"

    async def hash_password(password: str) -> str:
        hashed.append(password)
        return "new-argon2-hash"

    monkeypatch.setattr(public_account_service, "verify_password", verify)
    monkeypatch.setattr(public_account_service, "hash_password", hash_password)
    factory = _SessionFactory(user)

    with pytest.raises(AuthenticationError, match="Current password"):
        await public_account_service.change_public_account_password(
            factory,  # type: ignore[arg-type]
            uuid4(),
            current_password="incorrect",
            new_password="a sufficiently long password",
        )
    assert hashed == []

    await public_account_service.change_public_account_password(
        factory,  # type: ignore[arg-type]
        uuid4(),
        current_password="correct password",
        new_password="a sufficiently long password",
    )

    assert hashed == ["a sufficiently long password"]
    assert user.password_hash == "new-argon2-hash"


@pytest.mark.asyncio
async def test_public_password_hashes_with_argon2() -> None:
    user = SimpleNamespace(
        role=UserRole.PUBLIC,
        is_active=True,
        password_hash=await auth_service.hash_password("current account password"),
    )

    await public_account_service.change_public_account_password(
        _SessionFactory(user),  # type: ignore[arg-type]
        uuid4(),
        current_password="current account password",
        new_password="replacement account password",
    )

    assert user.password_hash.startswith("$argon2")
    assert await auth_service.verify_password("replacement account password", user.password_hash)
