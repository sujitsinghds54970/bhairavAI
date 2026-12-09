from fastapi import APIRouter

from src.schemas.common import Schema

router = APIRouter()


class HealthResponse(Schema):
    status: str
    version: str


@router.api_route(
    "/health",
    methods=["GET", "HEAD"],
    response_model=HealthResponse,
    tags=["health"],
)
async def get_health() -> HealthResponse:
    return HealthResponse(status="ok", version="0.1.0")
