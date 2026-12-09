import logging
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from openai import APIError
from pydantic import StringConstraints

from src.api.dependencies import get_current_tenant, get_current_user
from src.core.config import Settings
from src.schemas.common import Schema
from src.services.tts_service import synthesize_speech

logger = logging.getLogger(__name__)
router = APIRouter(dependencies=[Depends(get_current_tenant)])
AuthenticatedUser = Annotated[UUID, Depends(get_current_user)]


class SpeechRequest(Schema):
    text: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=4000),
    ]


@router.post("/speak", response_class=StreamingResponse)
async def speak_text(
    body: SpeechRequest,
    request: Request,
    _user_id: AuthenticatedUser,
) -> StreamingResponse:
    settings: Settings = request.app.state.settings
    if not settings.openai_api_key:
        raise HTTPException(
            status_code=503,
            detail="Speech synthesis is unavailable; configure OPENAI_API_KEY.",
        )
    try:
        audio = await synthesize_speech(body.text, settings)
    except APIError as exc:
        logger.exception("speech_synthesis_provider_failed")
        raise HTTPException(
            status_code=502,
            detail="The speech synthesis provider could not complete the request.",
        ) from exc
    return StreamingResponse(
        iter([audio]),
        media_type="audio/mpeg",
        headers={"Cache-Control": "no-store"},
    )
