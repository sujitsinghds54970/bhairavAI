"""Add tenant-scoped anonymized interaction feedback.

Revision ID: d8b31e6a904f
Revises: c3f8a1b7d204
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "d8b31e6a904f"
down_revision: str | None = "c3f8a1b7d204"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _enable_tenant_rls(table_name: str) -> None:
    op.execute(f"ALTER TABLE {table_name} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table_name} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"""
        CREATE POLICY tenant_isolation ON {table_name}
        USING (
            tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid
        )
        WITH CHECK (
            tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid
        )
        """
    )
    op.execute(
        f"GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE {table_name} TO bhairav_app"
    )


def upgrade() -> None:
    def common_columns() -> tuple[sa.Column, ...]:
        return (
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
                "user_id",
                postgresql.UUID(as_uuid=True),
                sa.ForeignKey("users.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column(
                "tenant_id",
                postgresql.UUID(as_uuid=True),
                sa.ForeignKey("tenants.id", ondelete="CASCADE"),
                nullable=False,
            ),
        )

    op.create_table(
        "interaction_logs",
        *common_columns(),
        sa.Column(
            "conversation_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("conversations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("prompt", sa.Text(), nullable=False),
        sa.Column("response", sa.Text(), nullable=False),
    )
    for column in ("user_id", "tenant_id", "conversation_id"):
        op.create_index(
            f"ix_interaction_logs_{column}",
            "interaction_logs",
            [column],
        )
    _enable_tenant_rls("interaction_logs")

    op.create_table(
        "feedback",
        *common_columns(),
        sa.Column(
            "interaction_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("interaction_logs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("rating", sa.String(length=16), nullable=False),
        sa.Column("edited_response", sa.Text()),
        sa.CheckConstraint(
            "rating IN ('positive', 'negative', 'edited')",
            name="ck_feedback_rating",
        ),
    )
    for column in ("user_id", "tenant_id", "interaction_id"):
        op.create_index(
            f"ix_feedback_{column}",
            "feedback",
            [column],
        )
    _enable_tenant_rls("feedback")


def downgrade() -> None:
    for table_name, columns in (
        ("feedback", ("interaction_id", "tenant_id", "user_id")),
        ("interaction_logs", ("conversation_id", "tenant_id", "user_id")),
    ):
        op.execute(f"ALTER TABLE {table_name} DISABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table_name} NO FORCE ROW LEVEL SECURITY")
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {table_name}")
        for column in columns:
            op.drop_index(f"ix_{table_name}_{column}", table_name=table_name)
        op.drop_table(table_name)
