from typing import Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel

from src.agents.models import ModelRouter
from src.api.dependencies import require_role

router = APIRouter(dependencies=[Depends(require_role("OWNER"))])


class ModelDescriptor(BaseModel):
    provider: str
    model: str


class ModelStatusResponse(BaseModel):
    active_provider: str | None
    active_model: str | None
    configured_primary: ModelDescriptor | None
    fallback_count: int
    last_fallback_provider: str | None
    last_fallback_model: str | None
    last_fallback_from_model: str | None


@router.get("/status", response_model=ModelStatusResponse, tags=["models"])
async def get_model_status(request: Request) -> dict[str, Any]:
    return ModelRouter(request.app.state.settings).get_status()
