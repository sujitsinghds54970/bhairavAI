"""Add user tenancy, SaaS usage tracking, and tenant RLS policies.

Revision ID: aa26f8c019de
Revises: d6c07eac5f18
Create Date: 2026-11-09 00:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "aa26f8c019de"
down_revision: str | None = "d6c07eac5f18"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TENANT_TABLES = (
    "businesses",
    "conversations",
    "approvals",
    "audit_events",
    "agent_runs",
    "document_chunks",
    "agent_scopes",
    "execution_traces",
    "notifications",
    "monitoring_configs",
    "vip_contacts",
)


def _create_tenant_policy(table_name: str) -> None:
    op.execute(f"ALTER TABLE {table_name} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table_name} FORCE ROW LEVEL SECURITY")
    op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {table_name}")
    op.execute(
        f"""
        CREATE POLICY tenant_isolation ON {table_name}
        USING (
            tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid
        )
        WITH CHECK (
            tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid
        )
        """
    )


def upgrade() -> None:
    op.execute("ALTER TYPE user_role ADD VALUE IF NOT EXISTS 'SUPER_ADMIN'")
    op.add_column("users", sa.Column("tenant_id", sa.Uuid(), nullable=True))
    op.execute(
        """
        UPDATE users
        SET tenant_id = (
            SELECT tenant_id
            FROM user_tenant_access
            WHERE user_tenant_access.user_id = users.id
            ORDER BY created_at
            LIMIT 1
        )
        """
    )
    op.alter_column("users", "tenant_id", nullable=False)
    op.create_foreign_key(
        "fk_users_tenant_id_tenants",
        "users",
        "tenants",
        ["tenant_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_index("ix_users_tenant_id", "users", ["tenant_id"])

    op.create_table(
        "user_usage",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("period_start", sa.Date(), nullable=False),
        sa.Column("tokens_used", sa.BigInteger(), server_default="0", nullable=False),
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
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "user_id",
            "tenant_id",
            "period_start",
            name="uq_user_usage_user_tenant_period",
        ),
    )
    op.create_index("ix_user_usage_user_id", "user_usage", ["user_id"])
    op.create_index("ix_user_usage_tenant_id", "user_usage", ["tenant_id"])

    for table_name in _TENANT_TABLES:
        _create_tenant_policy(table_name)

    op.execute("ALTER TABLE users ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE users FORCE ROW LEVEL SECURITY")
    op.execute("DROP POLICY IF EXISTS tenant_isolation ON users")
    op.execute(
        """
        CREATE POLICY tenant_isolation ON users
        USING (
            tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid
            OR EXISTS (
                SELECT 1
                FROM user_tenant_access
                WHERE user_tenant_access.user_id = users.id
                  AND user_tenant_access.tenant_id =
                      NULLIF(current_setting('app.current_tenant', true), '')::uuid
            )
        )
        WITH CHECK (
            tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid
            OR EXISTS (
                SELECT 1
                FROM user_tenant_access
                WHERE user_tenant_access.user_id = users.id
                  AND user_tenant_access.tenant_id =
                      NULLIF(current_setting('app.current_tenant', true), '')::uuid
            )
        )
        """
    )

    op.execute("ALTER TABLE user_usage ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE user_usage FORCE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY tenant_isolation ON user_usage
        USING (
            tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid
        )
        WITH CHECK (
            tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid
        )
        """
    )

    op.execute(
        """
        DO $$
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'bhairav_auth') THEN
                EXECUTE 'CREATE ROLE bhairav_auth NOLOGIN BYPASSRLS';
            END IF;
            EXECUTE format('GRANT bhairav_auth TO %I', current_user);
        END
        $$
        """
    )
    op.execute("ALTER ROLE bhairav_auth NOLOGIN BYPASSRLS")
    op.execute("GRANT SELECT ON TABLE users TO bhairav_auth")
    op.execute("GRANT CREATE ON SCHEMA public TO bhairav_auth")
    op.execute("SET ROLE bhairav_auth")
    op.execute(
        """
        CREATE FUNCTION public.bhairav_auth_user_by_email(p_email text)
        RETURNS SETOF public.users
        LANGUAGE sql
        SECURITY DEFINER
        SET search_path = pg_catalog, public
        AS $$
            SELECT users.*
            FROM public.users
            WHERE (
                (p_email IS NOT NULL AND users.email = lower(p_email))
                OR (p_email IS NULL AND users.is_superuser)
            )
            ORDER BY users.created_at
            LIMIT 2
        $$
        """
    )
    op.execute(
        """
        CREATE FUNCTION public.bhairav_auth_user_by_id(p_user_id uuid)
        RETURNS SETOF public.users
        LANGUAGE sql
        SECURITY DEFINER
        SET search_path = pg_catalog, public
        AS $$
            SELECT users.*
            FROM public.users
            WHERE users.id = p_user_id
            LIMIT 1
        $$
        """
    )
    op.execute(
        """
        CREATE FUNCTION public.bhairav_auth_setup_state()
        RETURNS TABLE(setup_allowed boolean, placeholder_user_id uuid)
        LANGUAGE sql
        SECURITY DEFINER
        SET search_path = pg_catalog, public
        AS $$
            WITH state AS (
                SELECT count(*) AS user_count, (array_agg(id))[1] AS first_user_id
                FROM public.users
            ), placeholder AS (
                SELECT users.id
                FROM public.users
                JOIN state ON state.first_user_id = users.id
                WHERE state.user_count = 1
                  AND users.email = 'super-ceo@bhairav.local'
                  AND users.is_superuser
                  AND users.password_hash LIKE 'disabled$%'
            )
            SELECT
                state.user_count = 0 OR EXISTS (SELECT 1 FROM placeholder),
                (SELECT placeholder.id FROM placeholder)
            FROM state
        $$
        """
    )
    op.execute("RESET ROLE")
    op.execute("REVOKE CREATE ON SCHEMA public FROM bhairav_auth")
    op.execute("REVOKE bhairav_auth FROM CURRENT_USER")
    op.execute(
        "REVOKE ALL ON FUNCTION public.bhairav_auth_user_by_email(text) FROM PUBLIC"
    )
    op.execute(
        "REVOKE ALL ON FUNCTION public.bhairav_auth_user_by_id(uuid) FROM PUBLIC"
    )
    op.execute(
        "REVOKE ALL ON FUNCTION public.bhairav_auth_setup_state() FROM PUBLIC"
    )
    op.execute(
        "GRANT EXECUTE ON FUNCTION public.bhairav_auth_user_by_email(text) TO bhairav_app"
    )
    op.execute(
        "GRANT EXECUTE ON FUNCTION public.bhairav_auth_user_by_id(uuid) TO bhairav_app"
    )
    op.execute(
        "GRANT EXECUTE ON FUNCTION public.bhairav_auth_setup_state() TO bhairav_app"
    )
    op.execute(
        "GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE user_usage TO bhairav_app"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE user_usage DISABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE user_usage NO FORCE ROW LEVEL SECURITY")
    op.execute("DROP POLICY IF EXISTS tenant_isolation ON user_usage")
    op.drop_index("ix_user_usage_tenant_id", table_name="user_usage")
    op.drop_index("ix_user_usage_user_id", table_name="user_usage")
    op.drop_table("user_usage")

    op.execute("ALTER TABLE users DISABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE users NO FORCE ROW LEVEL SECURITY")
    op.execute("DROP POLICY IF EXISTS tenant_isolation ON users")
    for table_name in _TENANT_TABLES:
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {table_name}")
        op.execute(
            f"""
            CREATE POLICY tenant_isolation ON {table_name}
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

    op.drop_index("ix_users_tenant_id", table_name="users")
    op.drop_constraint("fk_users_tenant_id_tenants", "users", type_="foreignkey")
    op.drop_column("users", "tenant_id")

    op.execute("GRANT bhairav_auth TO CURRENT_USER")
    op.execute("SET ROLE bhairav_auth")
    op.execute(
        "DROP FUNCTION public.bhairav_auth_user_by_email(text), "
        "public.bhairav_auth_user_by_id(uuid), public.bhairav_auth_setup_state()"
    )
    op.execute("RESET ROLE")
    op.execute("REVOKE bhairav_auth FROM CURRENT_USER")
    op.execute("REVOKE SELECT ON TABLE users FROM bhairav_auth")
    op.execute("DROP ROLE bhairav_auth")
    op.execute("DROP ROLE bhairav_auth")
