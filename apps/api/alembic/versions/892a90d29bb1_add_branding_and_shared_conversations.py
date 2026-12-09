"""Add persistent owner branding and public shared conversations.

Revision ID: 892a90d29bb1
Revises: 71cd20f32b6a
Create Date: 2026-03-26 00:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "892a90d29bb1"
down_revision: str | None = "71cd20f32b6a"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_SETTINGS_ID = "00000000-0000-0000-0000-000000000001"


def upgrade() -> None:
    op.create_table(
        "brand_settings",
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
        sa.Column("agent_name", sa.String(length=100), nullable=False),
        sa.Column("creator_name", sa.String(length=200), nullable=False),
        sa.Column("agent_description", sa.String(length=1000), nullable=False),
        sa.Column("primary_color", sa.String(length=7), nullable=False),
        sa.Column("background_color", sa.String(length=7), nullable=False),
        sa.Column("accent_color", sa.String(length=7), nullable=False),
        sa.Column("promo_content", sa.String(length=500)),
        sa.Column("promo_target_url", sa.String(length=2000)),
        sa.Column("promo_video_url", sa.String(length=2000)),
        sa.Column(
            "promo_is_active",
            sa.Boolean(),
            server_default=sa.false(),
            nullable=False,
        ),
    )
    op.create_table(
        "shared_conversations",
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
        sa.Column("messages", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    )
    op.create_index(
        "ix_shared_conversations_created_at",
        "shared_conversations",
        ["created_at"],
    )
    op.execute(
        "GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE brand_settings TO bhairav_app"
    )
    op.execute(
        "GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE shared_conversations TO bhairav_app"
    )
    op.execute(
        f"""
        INSERT INTO brand_settings (
            id, agent_name, creator_name, agent_description,
            primary_color, background_color, accent_color,
            promo_content, promo_target_url, promo_is_active
        )
        SELECT
            '{_SETTINGS_ID}'::uuid,
            'Bhairav',
            'Sujit Singh',
            'Your digital executive assistant.',
            '#14B8A6',
            '#0B0D11',
            '#2DD4BF',
            (SELECT content FROM promoted_messages WHERE is_active
             ORDER BY updated_at DESC LIMIT 1),
            (SELECT target_url FROM promoted_messages WHERE is_active
             ORDER BY updated_at DESC LIMIT 1),
            EXISTS (SELECT 1 FROM promoted_messages WHERE is_active)
        """
    )


def downgrade() -> None:
    op.drop_index("ix_shared_conversations_created_at", table_name="shared_conversations")
    op.drop_table("shared_conversations")
    op.drop_table("brand_settings")
