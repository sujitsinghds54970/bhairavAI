from fastapi import APIRouter

from src.api.v1.routes.admin import router as admin_router
from src.api.v1.routes.approvals import router as approvals_router
from src.api.v1.routes.audit import router as audit_router
from src.api.v1.routes.auth import router as auth_router
from src.api.v1.routes.billing import router as billing_router
from src.api.v1.routes.branding import router as branding_router
from src.api.v1.routes.chat import router as chat_router
from src.api.v1.routes.erp import router as erp_router
from src.api.v1.routes.feedback import router as feedback_router
from src.api.v1.routes.memory import router as memory_router
from src.api.v1.routes.models import router as models_router
from src.api.v1.routes.monitoring import router as monitoring_router
from src.api.v1.routes.owner import router as owner_router
from src.api.v1.routes.platform_admin import router as platform_admin_router
from src.api.v1.routes.public_chat import router as public_chat_router
from src.api.v1.routes.public_saas import router as public_saas_router
from src.api.v1.routes.shared_conversations import router as shared_conversations_router
from src.api.v1.routes.tts import router as tts_router
from src.api.v1.routes.upload import router as upload_router
from src.api.v1.routes.voice import router as voice_router
from src.api.v1.routes.webhooks import router as webhooks_router

router = APIRouter()
router.include_router(audit_router, prefix="/audit", tags=["audit"])
router.include_router(auth_router, prefix="/auth", tags=["auth"])
router.include_router(billing_router, prefix="/billing", tags=["billing"])
router.include_router(feedback_router, prefix="/feedback", tags=["feedback"])
router.include_router(branding_router, prefix="/branding", tags=["branding"])
router.include_router(chat_router, prefix="/chat", tags=["chat"])
router.include_router(public_chat_router, prefix="/public/chat", tags=["public-chat"])
router.include_router(
    shared_conversations_router,
    prefix="/public/chat/shared",
    tags=["shared-conversations"],
)
router.include_router(public_saas_router, prefix="/public", tags=["public"])
router.include_router(admin_router, prefix="/admin", tags=["admin"])
router.include_router(erp_router, prefix="/erp", tags=["erp"])
router.include_router(approvals_router, prefix="/approvals", tags=["approvals"])
router.include_router(memory_router, prefix="/memory", tags=["memory"])
router.include_router(models_router, prefix="/models", tags=["models"])
router.include_router(monitoring_router, prefix="/monitor", tags=["monitoring"])
router.include_router(owner_router, prefix="/owner", tags=["owner"])
router.include_router(tts_router, prefix="/tts", tags=["tts"])
router.include_router(upload_router, prefix="/upload", tags=["upload"])
router.include_router(voice_router, prefix="/voice", tags=["voice"])
router.include_router(webhooks_router, prefix="/webhooks", tags=["webhooks"])
router.include_router(platform_admin_router, prefix="/saas-admin", tags=["saas-admin"])
