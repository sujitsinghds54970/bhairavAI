import asyncio
import re
from pathlib import Path
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse

from src.api.dependencies import require_role
from src.schemas.branding import BrandingRead, OwnerBrandingUpdate, PublicBrandingRead
from src.services.branding_service import BrandingService

router = APIRouter()
OwnerUser = Annotated[UUID, Depends(require_role("OWNER"))]
_MAX_BRAND_ASSET_BYTES = 2 * 1024 * 1024
_ASSET_NAME_PATTERN = re.compile(r"^[0-9a-f]{32}\.(?:png|jpg|webp|ico)$")
_ASSET_TYPES = {
    "image/png": (".png", b"\x89PNG\r\n\x1a\n"),
    "image/jpeg": (".jpg", b"\xff\xd8\xff"),
    "image/webp": (".webp", None),
    "image/x-icon": (".ico", b"\x00\x00\x01\x00"),
    "image/vnd.microsoft.icon": (".ico", b"\x00\x00\x01\x00"),
}


@router.get("/public", response_model=PublicBrandingRead)
async def get_public_branding(request: Request) -> PublicBrandingRead:
    try:
        return await BrandingService(request.app.state.session_factory).get_public_settings(
            require_phone_otp_default=request.app.state.settings.require_phone_otp
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.get("/owner", response_model=BrandingRead)
async def get_owner_branding(
    request: Request,
    _owner_id: OwnerUser,
) -> BrandingRead:
    try:
        return await BrandingService(request.app.state.session_factory).get_owner_settings(
            require_phone_otp_default=request.app.state.settings.require_phone_otp
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.put("/owner", response_model=BrandingRead)
async def update_owner_branding(
    body: OwnerBrandingUpdate,
    request: Request,
    _owner_id: OwnerUser,
) -> BrandingRead:
    try:
        return await BrandingService(request.app.state.session_factory).update(body)
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.post("/owner/assets/{asset_kind}")
async def upload_brand_asset(
    asset_kind: str,
    request: Request,
    file: Annotated[UploadFile, File()],
    _owner_id: OwnerUser,
) -> dict[str, str]:
    if asset_kind not in {"logo", "favicon"}:
        raise HTTPException(status_code=404, detail="Brand asset type not found.")
    content_type = file.content_type or ""
    if content_type not in _ASSET_TYPES:
        raise HTTPException(status_code=415, detail="Upload a PNG, JPEG, WEBP, or ICO image.")
    extension, signature = _ASSET_TYPES[content_type]
    if asset_kind == "favicon" and content_type not in {
        "image/png",
        "image/x-icon",
        "image/vnd.microsoft.icon",
    }:
        raise HTTPException(status_code=415, detail="Favicons must be PNG or ICO images.")
    payload = await file.read(_MAX_BRAND_ASSET_BYTES + 1)
    if len(payload) > _MAX_BRAND_ASSET_BYTES:
        raise HTTPException(status_code=413, detail="Brand assets cannot exceed 2 MB.")
    valid_signature = (
        payload.startswith(signature)
        if signature is not None
        else len(payload) >= 12 and payload[:4] == b"RIFF" and payload[8:12] == b"WEBP"
    )
    if not payload or not valid_signature:
        raise HTTPException(status_code=415, detail="The uploaded file is not a valid image.")
    directory = Path(request.app.state.settings.branding_asset_dir)
    await asyncio.to_thread(directory.mkdir, parents=True, exist_ok=True)
    filename = f"{uuid4().hex}{extension}"
    await asyncio.to_thread((directory / filename).write_bytes, payload)
    return {"url": f"/api/v1/branding/assets/{filename}"}


@router.get("/assets/{asset_name}")
async def get_brand_asset(asset_name: str, request: Request) -> FileResponse:
    if not _ASSET_NAME_PATTERN.fullmatch(asset_name):
        raise HTTPException(status_code=404, detail="Brand asset not found.")
    path = Path(request.app.state.settings.branding_asset_dir) / asset_name
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Brand asset not found.")
    content_type = {
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".webp": "image/webp",
        ".ico": "image/x-icon",
    }[path.suffix]
    return FileResponse(
        path,
        media_type=content_type,
        headers={
            "Cache-Control": "public, max-age=31536000, immutable",
            "X-Content-Type-Options": "nosniff",
        },
    )
