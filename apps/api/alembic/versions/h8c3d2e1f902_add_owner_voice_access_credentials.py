"""Add Owner secure voice access credentials.

Revision ID: h8c3d2e1f902
Revises: g7b2e1c4d901
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "h8c3d2e1f902"
down_revision: str | None = "g7b2e1c4d901"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "owner_voice_access_credentials",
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
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("sentence_hash", sa.String(length=255), nullable=False),
        sa.Column("algorithm", sa.String(length=40), nullable=False, server_default="argon2id"),
        sa.Column("algorithm_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("revision", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("failed_attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "user_id",
            "tenant_id",
            name="uq_owner_voice_access_credential_owner_tenant",
        ),
    )
    op.create_index(
        "ix_owner_voice_access_credentials_user_id",
        "owner_voice_access_credentials",
        ["user_id"],
    )
    op.create_index(
        "ix_owner_voice_access_credentials_tenant_id",
        "owner_voice_access_credentials",
        ["tenant_id"],
    )
    op.execute(
        "ALTER TABLE owner_voice_access_credentials ENABLE ROW LEVEL SECURITY"
    )
    op.execute(
        "ALTER TABLE owner_voice_access_credentials FORCE ROW LEVEL SECURITY"
    )
    op.execute(
        """
        CREATE POLICY tenant_isolation ON owner_voice_access_credentials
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
        "GRANT SELECT, INSERT, UPDATE, DELETE "
        "ON TABLE owner_voice_access_credentials TO bhairav_app"
    )


def downgrade() -> None:
    op.execute(
        "DROP POLICY IF EXISTS tenant_isolation "
        "ON owner_voice_access_credentials"
    )
    op.execute(
        "ALTER TABLE owner_voice_access_credentials "
        "DISABLE ROW LEVEL SECURITY"
    )
    op.drop_index(
        "ix_owner_voice_access_credentials_tenant_id",
        table_name="owner_voice_access_credentials",
    )
    op.drop_index(
        "ix_owner_voice_access_credentials_user_id",
        table_name="owner_voice_access_credentials",
    )
    op.drop_table("owner_voice_access_credentials")
