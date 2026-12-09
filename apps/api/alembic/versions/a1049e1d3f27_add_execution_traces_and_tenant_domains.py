"""Add tenant domains and tenant-scoped execution traces.

Revision ID: a1049e1d3f27
Revises: c9218b72a4fd
Create Date: 2026-11-01 01:24:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "a1049e1d3f27"
down_revision: str | None = "c9218b72a4fd"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("tenants", sa.Column("domain", sa.String(length=253), nullable=True))
    op.create_index("ix_tenants_domain", "tenants", ["domain"], unique=True)
    op.create_table(
        "execution_traces",
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("conversation_id", sa.Uuid(), nullable=True),
        sa.Column("requested_by_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "llm_calls",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "tool_calls",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "reasoning_steps",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("final_outcome", sa.Text(), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["conversation_id"],
            ["conversations.id"],
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["requested_by_id"],
            ["users.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_execution_traces_tenant_id",
        "execution_traces",
        ["tenant_id"],
    )
    op.create_index(
        "ix_execution_traces_conversation_id",
        "execution_traces",
        ["conversation_id"],
    )
    op.create_index(
        "ix_execution_traces_requested_by_id",
        "execution_traces",
        ["requested_by_id"],
    )
    op.create_index("ix_execution_traces_status", "execution_traces", ["status"])
    op.create_index(
        "ix_execution_traces_tenant_created",
        "execution_traces",
        ["tenant_id", "created_at"],
    )
    op.execute("ALTER TABLE execution_traces ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE execution_traces FORCE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY tenant_isolation ON execution_traces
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
        "GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE execution_traces TO bhairav_app"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE execution_traces DISABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE execution_traces NO FORCE ROW LEVEL SECURITY")
    op.execute("DROP POLICY IF EXISTS tenant_isolation ON execution_traces")
    op.drop_index("ix_execution_traces_tenant_created", table_name="execution_traces")
    op.drop_index("ix_execution_traces_status", table_name="execution_traces")
    op.drop_index("ix_execution_traces_requested_by_id", table_name="execution_traces")
    op.drop_index("ix_execution_traces_conversation_id", table_name="execution_traces")
    op.drop_index("ix_execution_traces_tenant_id", table_name="execution_traces")
    op.drop_table("execution_traces")
    op.drop_index("ix_tenants_domain", table_name="tenants")
    op.drop_column("tenants", "domain")
