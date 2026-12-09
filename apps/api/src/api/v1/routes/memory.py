from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import async_sessionmaker

from src.api.dependencies import (
    get_current_tenant,
    get_current_user,
    require_private_tenant_user,
    require_role,
)
from src.memory.memory_service import MemoryService
from src.memory.rag import RAGIngestionService
from src.schemas.memory import (
    MemorySearchRequest,
    MemorySearchResponse,
    MemoryUploadRequest,
    MemoryUploadResponse,
)
from src.services.business_access import require_business_access

router = APIRouter(
    dependencies=[
        Depends(get_current_tenant),
        Depends(require_private_tenant_user),
        Depends(require_role("OWNER", "ADMIN", "MANAGER", "MEMBER", "VIEWER")),
    ]
)
AuthenticatedUser = Annotated[UUID, Depends(get_current_user)]


@router.post("/upload", response_model=MemoryUploadResponse, status_code=201)
async def upload_memory(
    body: MemoryUploadRequest,
    request: Request,
    user_id: AuthenticatedUser,
) -> MemoryUploadResponse:
    session_factory: async_sessionmaker = request.app.state.session_factory
    business_id = await require_business_access(
        session_factory,
        user_id=user_id,
        business_id=str(body.business_id),
        tenant_id=request.state.tenant_id,
    )
    memory_ids = await RAGIngestionService(
        session_factory,
        request.app.state.settings,
    ).ingest_document(
        body.text,
        business_id,
        body.metadata,
        tenant_id=request.state.tenant_id,
    )
    return MemoryUploadResponse(stored_count=len(memory_ids), memory_ids=memory_ids)


@router.post("/search", response_model=MemorySearchResponse)
async def search_memory(
    body: MemorySearchRequest,
    request: Request,
    user_id: AuthenticatedUser,
) -> MemorySearchResponse:
    session_factory: async_sessionmaker = request.app.state.session_factory
    business_id = await require_business_access(
        session_factory,
        user_id=user_id,
        business_id=str(body.business_id),
        tenant_id=request.state.tenant_id,
    )
    results = await MemoryService(
        session_factory,
        request.app.state.settings,
    ).search_memory(
        body.query,
        business_id,
        tenant_id=request.state.tenant_id,
        limit=body.limit,
    )
    return MemorySearchResponse.model_validate({"results": results})
