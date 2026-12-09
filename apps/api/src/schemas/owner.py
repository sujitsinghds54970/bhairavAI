from datetime import datetime

from pydantic import Field, SecretStr

from src.schemas.common import Schema


class OwnerProfileRead(Schema):
    email: str | None
    username: str | None


class OwnerProfileUpdate(Schema):
    email: str = Field(
        min_length=5,
        max_length=320,
        pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$",
    )
    username: str = Field(
        min_length=3,
        max_length=32,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]*$",
    )


class OwnerPasswordUpdate(Schema):
    current_password: SecretStr = Field(min_length=1, max_length=256)
    new_password: SecretStr = Field(min_length=12, max_length=256)


class OwnerPhoneOtpUpdate(Schema):
    require_phone_otp: bool


class OwnerManagedUser(Schema):
    user_id: str
    email: str | None
    phone_number: str | None
    username: str | None
    full_name: str
    signup_method: str
    created_at: datetime
    is_active: bool


class OwnerManagedUsersRead(Schema):
    users: list[OwnerManagedUser]
    require_phone_otp: bool
