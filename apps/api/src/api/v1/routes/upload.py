import asyncio
import tempfile
from pathlib import Path
from typing import Annotated, Any
from uuid import UUID, uuid4

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Form,
    HTTPException,
    Request,
    UploadFile,
)
from langchain_core.messages import SystemMessage
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.agents.tools.dataset_analysis import store_uploaded_dataset
from src.api.dependencies import get_current_tenant, get_current_user
from src.core.config import Settings
from src.core.exceptions import ResourceNotFoundError
from src.core.logging import get_logger
from src.memory.rag import RAGIngestionService
from src.services.business_access import require_business_access
from src.services.chat_service import prepare_chat

router = APIRouter(dependencies=[Depends(get_current_tenant)])
logger = get_logger(__name__)
AuthenticatedUser = Annotated[UUID, Depends(get_current_user)]
MAX_UPLOAD_BYTES = 25 * 1024 * 1024
ALLOWED_EXTENSIONS = {".pdf", ".docx", ".pptx", ".xlsx", ".csv"}
JOB_TTL_SECONDS = 86_400


async def process_document_upload(
    *,
    job_id: UUID,
    file_bytes: bytes,
    filename: str,
    business_id: str,
    tenant_id: UUID,
    user_id: UUID,
    conversation_id: UUID,
    thread_id: str,
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
    redis_client: Redis,
    graph: Any,
) -> None:
    job_key = f"document-upload:{tenant_id}:{user_id}:{job_id}"
    await redis_client.hset(job_key, mapping={"status": "processing", "filename": filename})
    try:
        if Path(filename).suffix.lower() in {".csv", ".xlsx"}:
            await store_uploaded_dataset(
                redis_client,
                tenant_id=tenant_id,
                user_id=user_id,
                conversation_id=conversation_id,
                dataset_id=job_id,
                filename=filename,
                contents=file_bytes,
            )
        from longparser import PipelineOrchestrator, ProcessingConfig

        with tempfile.TemporaryDirectory(prefix="bhairav-document-") as directory:
            path = Path(directory) / f"upload{Path(filename).suffix.lower()}"
            path.write_bytes(file_bytes)
            orchestrator = PipelineOrchestrator(ProcessingConfig())
            result = await asyncio.to_thread(orchestrator.process_file, path)
            markdown = orchestrator.extractor.to_markdown(result.document)

        memory_ids = await RAGIngestionService(session_factory, settings).ingest_document(
            markdown,
            business_id,
            {"source": filename, "business_id": business_id},
            tenant_id=tenant_id,
        )
        notice = f"Document {filename} uploaded and indexed successfully."
        await graph.aupdate_state(
            {"configurable": {"thread_id": thread_id}},
            {"messages": [SystemMessage(content=notice)]},
        )
        await redis_client.hset(
            job_key,
            mapping={
                "status": "completed",
                "filename": filename,
                "stored_count": str(len(memory_ids)),
                "conversation_id": str(conversation_id),
                "notice": notice,
            },
        )
    except Exception as exc:
        logger.exception(
            "document_upload_processing_failed",
            job_id=str(job_id),
            filename=filename,
            tenant_id=str(tenant_id),
        )
        await redis_client.hset(
            job_key,
            mapping={
                "status": "failed",
                "filename": filename,
                "error": (
                    "Document parsing or indexing failed. Check API logs for diagnostic details."
                ),
                "exception_type": type(exc).__name__,
            },
        )
    finally:
        await redis_client.expire(job_key, JOB_TTL_SECONDS)


@router.post("/document", status_code=202)
async def upload_document(
    request: Request,
    background_tasks: BackgroundTasks,
    user_id: AuthenticatedUser,
    file: Annotated[UploadFile, File()],
    business_id: Annotated[UUID, Form()],
    conversation_id: Annotated[UUID | None, Form()] = None,
) -> dict[str, str]:
    filename = Path(file.filename or "document").name
    extension = Path(filename).suffix.lower()
    if extension not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=415,
            detail="Upload a PDF, DOCX, PPTX, XLSX, or CSV document.",
        )
    file_bytes = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(file_bytes) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="Document exceeds the 25 MB upload limit.")
    if not file_bytes:
        raise HTTPException(status_code=400, detail="The uploaded document is empty.")

    session_factory: async_sessionmaker[AsyncSession] = request.app.state.session_factory
    validated_business_id = await require_business_access(
        session_factory,
        user_id=user_id,
        business_id=str(business_id),
        tenant_id=request.state.tenant_id,
    )
    conversation_id, _, thread_id = await prepare_chat(
        session_factory,
        user_id=user_id,
        conversation_id=conversation_id,
        business_id=business_id,
        tenant_id=request.state.tenant_id,
        title=f"Document: {filename}",
    )
    job_id = uuid4()
    redis_client: Redis = request.app.state.redis
    job_key = f"document-upload:{request.state.tenant_id}:{user_id}:{job_id}"
    await redis_client.hset(
        job_key,
        mapping={
            "status": "queued",
            "filename": filename,
            "conversation_id": str(conversation_id),
        },
    )
    await redis_client.expire(job_key, JOB_TTL_SECONDS)
    background_tasks.add_task(
        process_document_upload,
        job_id=job_id,
        file_bytes=file_bytes,
        filename=filename,
        business_id=str(validated_business_id),
        tenant_id=request.state.tenant_id,
        user_id=user_id,
        conversation_id=conversation_id,
        thread_id=thread_id,
        session_factory=session_factory,
        settings=request.app.state.settings,
        redis_client=redis_client,
        graph=request.app.state.graph,
    )
    return {
        "job_id": str(job_id),
        "status": "queued",
        "conversation_id": str(conversation_id),
    }


@router.get("/document/{job_id}")
async def document_upload_status(
    job_id: UUID,
    request: Request,
    user_id: AuthenticatedUser,
) -> dict[str, str]:
    key = f"document-upload:{request.state.tenant_id}:{user_id}:{job_id}"
    result = await request.app.state.redis.hgetall(key)
    if not result:
        raise ResourceNotFoundError("Document upload job not found")
    return result
