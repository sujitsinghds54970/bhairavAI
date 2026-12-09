from pydantic import Field, SecretStr, field_validator

from src.schemas.common import Schema


class PublicAccountProfileRead(Schema):
    email: str | None
    username: str | None
    full_name: str
    phone_number: str | None


class PublicAccountProfileUpdate(Schema):
    full_name: str = Field(min_length=1, max_length=200)
    email: str | None = Field(
        default=None,
        max_length=320,
        pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$",
    )
    username: str | None = Field(
        default=None,
        min_length=3,
        max_length=32,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]*$",
    )

    @field_validator("full_name")
    @classmethod
    def normalize_full_name(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Full name cannot be empty.")
        return normalized

    @field_validator("email", "username", mode="before")
    @classmethod
    def normalize_optional_fields(cls, value: str | None) -> str | None:
        if value is None or not str(value).strip():
            return None
        return str(value).strip()


class PublicAccountPasswordUpdate(Schema):
    current_password: SecretStr = Field(min_length=1, max_length=256)
    new_password: SecretStr = Field(min_length=12, max_length=256)
