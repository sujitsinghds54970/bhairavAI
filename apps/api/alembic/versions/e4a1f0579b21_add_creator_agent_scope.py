"""Add isolated creator agent access for owners and admins.

Revision ID: e4a1f0579b21
Revises: c9218b72a4fd
Create Date: 2026-11-01 18:05:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "e4a1f0579b21"
down_revision: str | None = "c9218b72a4fd"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _update_creator_scope(*, add_creator: bool) -> None:
    tenants = sa.table("tenants", sa.column("id", sa.Uuid()))
    scopes = sa.table(
        "agent_scopes",
        sa.column("tenant_id", sa.Uuid()),
        sa.column(
            "role",
            postgresql.ENUM(*("OWNER", "ADMIN", "MANAGER", "MEMBER", "VIEWER"),
                            name="user_role", create_type=False),
        ),
        sa.column("allowed_agents", postgresql.JSONB()),
    )
    connection = op.get_bind()
    for tenant_id in connection.execute(sa.select(tenants.c.id)).scalars():
        connection.execute(
            sa.text("SELECT set_config('app.current_tenant_id', :tenant_id, true)"),
            {"tenant_id": str(tenant_id)},
        )
        for role in ("OWNER", "ADMIN"):
            row = connection.execute(
                sa.select(scopes.c.allowed_agents).where(
                    scopes.c.tenant_id == tenant_id,
                    scopes.c.role == role,
                )
            ).scalar_one_or_none()
            if row is None:
                continue
            allowed = list(row or [])
            if add_creator and "creator_agent" not in allowed:
                allowed.append("creator_agent")
            elif not add_creator:
                allowed = [agent for agent in allowed if agent != "creator_agent"]
            connection.execute(
                scopes.update()
                .where(scopes.c.tenant_id == tenant_id, scopes.c.role == role)
                .values(allowed_agents=allowed)
            )


def upgrade() -> None:
    _update_creator_scope(add_creator=True)


def downgrade() -> None:
    _update_creator_scope(add_creator=False)
