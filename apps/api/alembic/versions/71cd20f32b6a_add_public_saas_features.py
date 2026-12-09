"""Add social identities, public roles, subscriptions, and promoted messages.

Revision ID: 71cd20f32b6a
Revises: f49c82d1a607
Create Date: 2026-03-26 00:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "71cd20f32b6a"
down_revision: str | None = "f49c82d1a607"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _create_tenant_rls(table_name: str) -> None:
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
    op.execute("ALTER TYPE user_role ADD VALUE IF NOT EXISTS 'PUBLIC'")
    op.create_table(
        "social_identities",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("provider", sa.String(length=16), nullable=False),
        sa.Column("subject", sa.String(length=255), nullable=False),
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
        sa.UniqueConstraint("provider", "subject", name="uq_social_identity_provider_subject"),
    )
    op.create_index("ix_social_identities_user_id", "social_identities", ["user_id"])
    op.create_index("ix_social_identities_tenant_id", "social_identities", ["tenant_id"])
    _create_tenant_rls("social_identities")

    op.create_table(
        "stripe_subscriptions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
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
        sa.Column("stripe_customer_id", sa.String(length=255), unique=True),
        sa.Column("stripe_subscription_id", sa.String(length=255), unique=True),
        sa.Column("plan", sa.String(length=32), server_default="free", nullable=False),
        sa.Column("status", sa.String(length=32), server_default="inactive", nullable=False),
        sa.Column("current_period_end", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("user_id", "tenant_id", name="uq_stripe_subscription_user_tenant"),
    )
    op.create_index("ix_stripe_subscriptions_user_id", "stripe_subscriptions", ["user_id"])
    op.create_index("ix_stripe_subscriptions_tenant_id", "stripe_subscriptions", ["tenant_id"])
    _create_tenant_rls("stripe_subscriptions")

    op.create_table(
        "promoted_messages",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("content", sa.String(length=500), nullable=False),
        sa.Column("target_url", sa.String(length=2000)),
        sa.Column("is_active", sa.Boolean(), server_default=sa.false(), nullable=False),
    )
    op.create_index("ix_promoted_messages_is_active", "promoted_messages", ["is_active"])
    op.execute(
        "GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE promoted_messages TO bhairav_app"
    )


def downgrade() -> None:
    op.drop_index("ix_promoted_messages_is_active", table_name="promoted_messages")
    op.drop_table("promoted_messages")
    for table_name in ("stripe_subscriptions", "social_identities"):
        op.execute(f"ALTER TABLE {table_name} DISABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table_name} NO FORCE ROW LEVEL SECURITY")
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {table_name}")
        op.drop_table(table_name)
