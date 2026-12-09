"""Add specialist-agent and calculator scopes to existing tenants.

Revision ID: c9218b72a4fd
Revises: f24e91a6b0c1
Create Date: 2026-11-01 00:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "c9218b72a4fd"
down_revision: str | None = "f24e91a6b0c1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_AGENT_SCOPES: dict[str, tuple[list[str], list[str]]] = {
    "OWNER": (
        ["finance_agent", "research_agent", "operations_agent"],
        ["calculator"],
    ),
    "ADMIN": (
        ["finance_agent", "research_agent", "operations_agent"],
        ["calculator"],
    ),
    "MANAGER": (
        ["finance_agent", "research_agent", "operations_agent"],
        ["calculator"],
    ),
    "MEMBER": (
        ["research_agent", "operations_agent"],
        [],
    ),
    "VIEWER": ([], []),
}
_ROLE_VALUES = tuple(_AGENT_SCOPES)


def upgrade() -> None:
    tenants = sa.table("tenants", sa.column("id", sa.Uuid()))
    agent_scopes = sa.table(
        "agent_scopes",
        sa.column("tenant_id", sa.Uuid()),
        sa.column(
            "role",
            postgresql.ENUM(*_ROLE_VALUES, name="user_role", create_type=False),
        ),
        sa.column("allowed_agents", postgresql.JSONB()),
        sa.column("allowed_tools", postgresql.JSONB()),
    )
    connection = op.get_bind()
    tenant_ids = connection.execute(sa.select(tenants.c.id)).scalars()
    for tenant_id in tenant_ids:
        connection.execute(
            sa.text("SELECT set_config('app.current_tenant_id', :tenant_id, true)"),
            {"tenant_id": str(tenant_id)},
        )
        rows = connection.execute(
            sa.select(
                agent_scopes.c.role,
                agent_scopes.c.allowed_agents,
                agent_scopes.c.allowed_tools,
            ).where(agent_scopes.c.tenant_id == tenant_id)
        ).mappings()
        for row in rows:
            added_agents, added_tools = _AGENT_SCOPES.get(row["role"], ([], []))
            allowed_agents = list(row["allowed_agents"] or [])
            allowed_tools = list(row["allowed_tools"] or [])
            updated_agents = allowed_agents + [
                item for item in added_agents if item not in allowed_agents
            ]
            updated_tools = allowed_tools + [
                item for item in added_tools if item not in allowed_tools
            ]
            if updated_agents != allowed_agents or updated_tools != allowed_tools:
                connection.execute(
                    agent_scopes.update()
                    .where(agent_scopes.c.tenant_id == tenant_id)
                    .where(agent_scopes.c.role == row["role"])
                    .values(allowed_agents=updated_agents, allowed_tools=updated_tools)
                )


def downgrade() -> None:
    tenants = sa.table("tenants", sa.column("id", sa.Uuid()))
    agent_scopes = sa.table(
        "agent_scopes",
        sa.column("tenant_id", sa.Uuid()),
        sa.column(
            "role",
            postgresql.ENUM(*_ROLE_VALUES, name="user_role", create_type=False),
        ),
        sa.column("allowed_agents", postgresql.JSONB()),
        sa.column("allowed_tools", postgresql.JSONB()),
    )
    connection = op.get_bind()
    tenant_ids = connection.execute(sa.select(tenants.c.id)).scalars()
    for tenant_id in tenant_ids:
        connection.execute(
            sa.text("SELECT set_config('app.current_tenant_id', :tenant_id, true)"),
            {"tenant_id": str(tenant_id)},
        )
        rows = connection.execute(
            sa.select(
                agent_scopes.c.role,
                agent_scopes.c.allowed_agents,
                agent_scopes.c.allowed_tools,
            ).where(agent_scopes.c.tenant_id == tenant_id)
        ).mappings()
        for row in rows:
            added_agents, added_tools = _AGENT_SCOPES.get(row["role"], ([], []))
            connection.execute(
                agent_scopes.update()
                .where(agent_scopes.c.tenant_id == tenant_id)
                .where(agent_scopes.c.role == row["role"])
                .values(
                    allowed_agents=[
                        item
                        for item in (row["allowed_agents"] or [])
                        if item not in added_agents
                    ],
                    allowed_tools=[
                        item
                        for item in (row["allowed_tools"] or [])
                        if item not in added_tools
                    ],
                )
            )
