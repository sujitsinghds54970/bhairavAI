"""Allow tenant-wide episodic memory without a business association.

Revision ID: b25d8b7cc1f4
Revises: a1049e1d3f27
Create Date: 2026-11-01 01:45:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "b25d8b7cc1f4"
down_revision: str | None = "a1049e1d3f27"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.alter_column(
        "document_chunks",
        "business_id",
        existing_type=sa.String(length=36),
        nullable=True,
    )


def downgrade() -> None:
    connection = op.get_bind()
    tenants = sa.table("tenants", sa.column("id", sa.Uuid()))
    tenant_ids = connection.execute(sa.select(tenants.c.id)).scalars()
    for tenant_id in tenant_ids:
        connection.execute(
            sa.text("SELECT set_config('app.current_tenant_id', :tenant_id, true)"),
            {"tenant_id": str(tenant_id)},
        )
        connection.execute(
            sa.text(
                "UPDATE document_chunks SET business_id = tenant_id::text "
                "WHERE tenant_id = :tenant_id AND business_id IS NULL"
            ),
            {"tenant_id": tenant_id},
        )
    op.alter_column(
        "document_chunks",
        "business_id",
        existing_type=sa.String(length=36),
        nullable=False,
    )
