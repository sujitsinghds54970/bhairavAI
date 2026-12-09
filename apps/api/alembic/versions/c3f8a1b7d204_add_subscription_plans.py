"""Add tenant-scoped subscription plans.

Revision ID: c3f8a1b7d204
Revises: a6c41d9e2b73
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "c3f8a1b7d204"
down_revision: str | None = "a6c41d9e2b73"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "subscription_plans",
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
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("description", sa.String(length=500)),
        sa.Column("price_cents", sa.Integer(), nullable=False),
        sa.Column(
            "currency",
            sa.String(length=3),
            server_default="usd",
            nullable=False,
        ),
        sa.Column(
            "billing_interval",
            sa.String(length=16),
            server_default="month",
            nullable=False,
        ),
        sa.Column(
            "features",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("stripe_price_id", sa.String(length=255)),
        sa.Column(
            "is_active",
            sa.Boolean(),
            server_default=sa.true(),
            nullable=False,
        ),
        sa.UniqueConstraint(
            "tenant_id",
            "name",
            name="uq_subscription_plan_tenant_name",
        ),
        sa.UniqueConstraint(
            "tenant_id",
            "stripe_price_id",
            name="uq_subscription_plan_tenant_price",
        ),
    )
    op.create_index(
        "ix_subscription_plans_tenant_id",
        "subscription_plans",
        ["tenant_id"],
    )
    op.execute("ALTER TABLE subscription_plans ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE subscription_plans FORCE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY tenant_isolation ON subscription_plans
        USING (
            tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid
        )
        WITH CHECK (
            tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid
        )
        """
    )
    op.execute(
        "GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE subscription_plans TO bhairav_app"
    )
    op.add_column(
        "stripe_subscriptions",
        sa.Column(
            "plan_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("subscription_plans.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.create_index(
        "ix_stripe_subscriptions_plan_id",
        "stripe_subscriptions",
        ["plan_id"],
    )
    op.alter_column(
        "stripe_subscriptions",
        "plan",
        existing_type=sa.String(length=32),
        type_=sa.String(length=100),
        existing_nullable=False,
    )


def downgrade() -> None:
    op.execute(
        "UPDATE stripe_subscriptions SET plan = left(plan, 32) WHERE length(plan) > 32"
    )
    op.alter_column(
        "stripe_subscriptions",
        "plan",
        existing_type=sa.String(length=100),
        type_=sa.String(length=32),
        existing_nullable=False,
    )
    op.drop_index("ix_stripe_subscriptions_plan_id", table_name="stripe_subscriptions")
    op.drop_column("stripe_subscriptions", "plan_id")
    op.execute("ALTER TABLE subscription_plans DISABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE subscription_plans NO FORCE ROW LEVEL SECURITY")
    op.execute("DROP POLICY IF EXISTS tenant_isolation ON subscription_plans")
    op.drop_index("ix_subscription_plans_tenant_id", table_name="subscription_plans")
    op.drop_table("subscription_plans")
