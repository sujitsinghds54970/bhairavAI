"""Add tenant-scoped chat model configuration.

Revision ID: 8d21a6c5f3b4
Revises: c6e4a20b19d7
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "8d21a6c5f3b4"
down_revision: str | None = "c6e4a20b19d7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "model_configs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("public_model", sa.String(length=300)),
        sa.Column("owner_model", sa.String(length=300)),
        sa.Column(
            "use_public_default",
            sa.Boolean(),
            server_default=sa.false(),
            nullable=False,
        ),
        sa.Column(
            "use_owner_default",
            sa.Boolean(),
            server_default=sa.false(),
            nullable=False,
        ),
        sa.UniqueConstraint("tenant_id", name="uq_model_configs_tenant_id"),
    )
    op.execute("ALTER TABLE model_configs ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE model_configs FORCE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY tenant_isolation ON model_configs
        USING (
            tenant_id = NULLIF(
                current_setting('app.current_tenant_id', true),
                ''
            )::uuid
        )
        WITH CHECK (
            tenant_id = NULLIF(
                current_setting('app.current_tenant_id', true),
                ''
            )::uuid
        )
        """
    )
    op.execute(
        "GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE model_configs TO bhairav_app"
    )


def downgrade() -> None:
    op.execute("DROP POLICY tenant_isolation ON model_configs")
    op.drop_table("model_configs")
