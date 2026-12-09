"""Seed the ephemeral public-chat tenant.

Revision ID: f49c82d1a607
Revises: e4a1f0579b21
Create Date: 2026-11-12 00:00:00.000000
"""

from collections.abc import Sequence

from alembic import op

revision: str = "f49c82d1a607"
down_revision: tuple[str, str] | None = ("aa26f8c019de", "e4a1f0579b21")
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_PUBLIC_TENANT_ID = "f49c82d1-a607-4a00-8000-000000000001"


def upgrade() -> None:
    op.execute(
        f"""
        INSERT INTO tenants (id, name, slug)
        VALUES ('{_PUBLIC_TENANT_ID}', 'Bhairav Public', 'public')
        ON CONFLICT (slug) DO NOTHING
        """
    )


def downgrade() -> None:
    op.execute(
        f"""
        DELETE FROM tenants
        WHERE id = '{_PUBLIC_TENANT_ID}' AND slug = 'public'
        """
    )
