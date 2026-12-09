import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from time import perf_counter
from uuid import UUID

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from langchain_core.messages import HumanMessage
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from redis.asyncio import Redis
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware
from sqlalchemy import select
from sqlalchemy.engine import make_url

from src.agents.graph import build_graph
from src.api.v1.router import router as api_router
from src.api.v1.routes.auth import limiter
from src.api.v1.routes.health import router as health_router
from src.core.config import Settings, get_settings
from src.core.exceptions import register_exception_handlers
from src.core.logging import configure_logging, get_logger
from src.core.middleware import TenantContextMiddleware
from src.core.rbac import UserRole, resolve_agent_scope
from src.core.tenant_context import current_tenant_id
from src.db.models.agent_scope import AgentScope
from src.db.models.tenant import Tenant
from src.db.models.user_tenant_access import UserTenantAccess
from src.db.session import create_database_engine, create_session_factory
from src.services.chat_service import prepare_chat
from src.services.finance_monitor import run_finance_monitor_cycle
from src.services.notification_service import monitor_business_health
from src.services.observability import configure_tracing, shutdown_tracing
from src.services.voice_service import VoiceBiometricsService, is_mock_voice_enrollment

logger = get_logger(__name__)


async def _monitoring_scheduler(app: FastAPI) -> None:
    while True:
        try:
            async with app.state.session_factory() as session:
                tenant_ids = list(await session.scalars(select(Tenant.id)))
            for tenant_id in tenant_ids:
                try:
                    result = await monitor_business_health(
                        app.state.session_factory,
                        tenant_id=tenant_id,
                        redis_client=app.state.redis,
                    )
                    critical_alerts = result.get("critical_alerts", [])
                    alert_email = app.state.settings.monitor_alert_email
                    if critical_alerts and alert_email:
                        await _stage_monitor_alert_email(
                            app,
                            tenant_id=tenant_id,
                            recipient=alert_email,
                            alerts=critical_alerts,
                        )
                except Exception:
                    logger.exception("business_monitor_cycle_failed", tenant_id=str(tenant_id))
        except Exception:
            logger.exception("business_monitor_scheduler_iteration_failed")
        await asyncio.sleep(60)


async def _finance_monitor_scheduler(app: FastAPI) -> None:
    while True:
        try:
            result = await run_finance_monitor_cycle(
                app.state.session_factory,
                app.state.redis,
                app.state.settings,
            )
            if result.get("alerts_created", 0):
                logger.info(
                    "finance_monitor_alerts_created",
                    tenant_id=app.state.settings.finance_tenant_id,
                    alert_count=result["alerts_created"],
                )
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("finance_monitor_cycle_failed")
        await asyncio.sleep(60 * 60)


async def _stage_monitor_alert_email(
    app: FastAPI,
    *,
    tenant_id: UUID,
    recipient: str,
    alerts: list[str],
) -> None:
    session_factory = app.state.session_factory
    tenant_token = current_tenant_id.set(tenant_id)
    try:
        async with session_factory() as session:
            owner_access = await session.scalar(
                select(UserTenantAccess)
                .where(
                    UserTenantAccess.tenant_id == tenant_id,
                    UserTenantAccess.role == UserRole.OWNER,
                )
                .order_by(UserTenantAccess.created_at)
            )
            if owner_access is None:
                logger.warning("monitor_email_approval_skipped", tenant_id=str(tenant_id))
                return
            scope = await session.scalar(
                select(AgentScope).where(
                    AgentScope.tenant_id == tenant_id,
                    AgentScope.role == UserRole.OWNER,
                )
            )
        if scope is None:
            logger.warning("monitor_email_approval_skipped", tenant_id=str(tenant_id))
            return
        allowed_agents, allowed_tools = resolve_agent_scope(
            UserRole.OWNER,
            scope.allowed_agents,
            scope.allowed_tools,
        )
        summary = "\n".join(f"- {alert}" for alert in alerts)
        task = (
            f"Send an email to {recipient} about today's Vaidyavihar monitoring alerts. "
            f"Summary:\n{summary}"
        )
        conversation_id, owner_id, thread_id = await prepare_chat(
            session_factory,
            user_id=owner_access.user_id,
            conversation_id=None,
            business_id=None,
            tenant_id=tenant_id,
            title="Monitoring alert email approval",
        )
        await app.state.graph.ainvoke(
            {
                "messages": [HumanMessage(content=task)],
                "task": task,
                "image_data": "",
                "business_id": "",
                "tenant_id": str(tenant_id),
                "user_id": str(owner_id),
                "conversation_id": str(conversation_id),
                "user_role": UserRole.OWNER.value,
                "allowed_agents": allowed_agents,
                "allowed_tools": allowed_tools,
                "risk_level": "low",
                "requires_approval": False,
                "pending_action": {},
                "approval_id": "",
                "memory_context": "",
                "tool_results": [],
                "audit_trail": [],
                "artifacts": [],
            },
            config={
                "configurable": {
                    "thread_id": thread_id,
                    "session_factory": session_factory,
                    "actor_user_id": str(owner_id),
                    "conversation_id": str(conversation_id),
                    "business_id": "",
                    "tenant_id": str(tenant_id),
                    "settings": app.state.settings,
                }
            },
        )
    finally:
        current_tenant_id.reset(tenant_token)


async def _warm_voice_models(settings: Settings) -> bool:
    started_at = perf_counter()
    try:
        await VoiceBiometricsService().warmup(
            include_transcriber=not is_mock_voice_enrollment(settings)
        )
    except Exception:
        logger.exception("voice_model_warmup_failed")
        return False
    else:
        logger.info(
            "voice_models_ready",
            duration_seconds=round(perf_counter() - started_at, 2),
        )
        return True


def _start_voice_model_warmup(settings: Settings) -> asyncio.Task[bool] | None:
    if not settings.voice_model_warmup:
        return None
    return asyncio.create_task(_warm_voice_models(settings))


def rate_limit_exceeded_handler(request: Request, exc: Exception) -> Response:
    if not isinstance(exc, RateLimitExceeded):
        raise exc
    return _rate_limit_exceeded_handler(request, exc)


def create_app(settings: Settings | None = None) -> FastAPI:
    app_settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
        configure_logging(app_settings.log_level)
        configure_tracing(app_settings)
        engine = create_database_engine(app_settings.database_url)
        redis_client: Redis = Redis.from_url(
            app_settings.redis_url,
            encoding="utf-8",
            decode_responses=True,
        )
        app.state.engine = engine
        app.state.session_factory = create_session_factory(engine)
        app.state.redis = redis_client

        try:
            async with engine.connect() as connection:
                await connection.exec_driver_sql("SELECT 1")
            await redis_client.ping()
            checkpoint_url = make_url(app_settings.database_url).set(drivername="postgresql")
            async with AsyncPostgresSaver.from_conn_string(
                checkpoint_url.render_as_string(hide_password=False)
            ) as checkpointer:
                await checkpointer.setup()
                app.state.checkpointer = checkpointer
                app.state.graph = build_graph(checkpointer, settings=app_settings)
                if app_settings.deployment_mode == "personal":
                    app.state.monitoring_task = asyncio.create_task(
                        _monitoring_scheduler(app)
                    )
                    app.state.finance_monitor_task = asyncio.create_task(
                        _finance_monitor_scheduler(app)
                    )
                voice_model_warmup = _start_voice_model_warmup(app_settings)
                if voice_model_warmup is not None:
                    app.state.voice_model_warmup = voice_model_warmup
                logger.info("application_started", version=app.version)
                yield
        except Exception:
            logger.exception("application_lifespan_failed")
            raise
        finally:
            warmup_task = getattr(app.state, "voice_model_warmup", None)
            monitoring_task = getattr(app.state, "monitoring_task", None)
            finance_monitor_task = getattr(app.state, "finance_monitor_task", None)
            for task in (monitoring_task, finance_monitor_task):
                if task is None or task.done():
                    continue
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass
            if warmup_task is not None and not warmup_task.done():
                warmup_task.cancel()
                try:
                    await warmup_task
                except asyncio.CancelledError:
                    pass
            try:
                await redis_client.aclose()
            finally:
                await engine.dispose()
                shutdown_tracing()
                logger.info("application_stopped")

    app = FastAPI(
        title=app_settings.app_name,
        version="0.1.0",
        lifespan=lifespan,
    )
    app.state.settings = app_settings
    app.state.limiter = limiter
    app.add_exception_handler(RateLimitExceeded, rate_limit_exceeded_handler)
    allowed_origins = list(dict.fromkeys(app_settings.cors_origin_list))
    app.add_middleware(
        CORSMiddleware,
        allow_origins=allowed_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.add_middleware(SlowAPIMiddleware)
    app.add_middleware(TenantContextMiddleware)
    register_exception_handlers(app)
    app.include_router(health_router)
    app.include_router(api_router, prefix="/api/v1")
    return app


app = create_app()
