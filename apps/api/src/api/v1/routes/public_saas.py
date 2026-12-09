from fastapi import APIRouter, HTTPException, Request

from src.services.branding_service import BrandingService

router = APIRouter()


@router.get("/ads")
async def get_active_promotion(request: Request) -> dict[str, str | None] | None:
    try:
        message = await BrandingService(request.app.state.session_factory).get_active_promotion()
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return message.model_dump() if message is not None else None
