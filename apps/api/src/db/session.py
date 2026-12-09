from sqlalchemy import event, text
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import Session
from sqlalchemy.orm.session import SessionTransaction

from src.core.tenant_context import current_tenant_id


@event.listens_for(Session, "after_begin")
def set_postgres_tenant_context(
    session: Session,
    transaction: SessionTransaction,
    connection: Connection,
) -> None:
    tenant_id = current_tenant_id.get()
    connection.execute(text("SET LOCAL ROLE bhairav_app"))
    configured_tenant = str(tenant_id) if tenant_id is not None else ""
    connection.execute(
        text(
            "SELECT set_config('app.current_tenant', :tenant_id, true), "
            "set_config('app.current_tenant_id', :tenant_id, true)"
        ),
        {"tenant_id": configured_tenant},
    )


def create_database_engine(database_url: str) -> AsyncEngine:
    if not database_url.startswith("postgresql+asyncpg://"):
        raise ValueError("DATABASE_URL must use PostgreSQL with the asyncpg driver.")
    return create_async_engine(
        database_url,
        pool_pre_ping=True,
        pool_size=5,
        max_overflow=10,
    )


def create_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(
        bind=engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )
