from enum import StrEnum

from pydantic import Field

from src.schemas.common import Schema


class AvailableChatModel(Schema):
    id: str
    provider: str
    model: str


class ModelSource(StrEnum):
    CLOUD = "CLOUD"
    LOCAL = "LOCAL"


class OwnerModelConfigUpdate(Schema):
    public_model: str | None = Field(default=None, max_length=300)
    owner_model: str | None = Field(default=None, max_length=300)
    use_public_default: bool = False
    use_owner_default: bool = False
    model_source: ModelSource = ModelSource.CLOUD
    enable_pii_masking: bool = True


class OwnerModelConfigRead(OwnerModelConfigUpdate):
    available_models: list[AvailableChatModel]
