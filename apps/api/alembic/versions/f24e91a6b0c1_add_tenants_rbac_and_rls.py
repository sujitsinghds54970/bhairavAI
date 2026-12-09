"""Add tenant-scoped access control and row-level security.

Revision ID: f24e91a6b0c1
Revises: d8a4c3917e2b
Create Date: 2026-10-31 11:30:00.000000
"""

from collections.abc import Sequence
from uuid import uuid4

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "f24e91a6b0c1"
down_revision: str | None = "d8a4c3917e2b"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_ROLE_VALUES = ("OWNER", "ADMIN", "MANAGER", "MEMBER", "VIEWER")
_TENANT_TABLES = (
    "businesses",
    "conversations",
    "approvals",
    "audit_events",
    "agent_runs",
    "document_chunks",
    "agent_scopes",
)


def _create_tenant_rls(table_name: str) -> None:
    op.execute(f"ALTER TABLE {table_name} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table_name} FORCE ROW LEVEL SECURITY")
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


def upgrade() -> None:
    role_enum = postgresql.ENUM(*_ROLE_VALUES, name="user_role", create_type=False)
    role_enum.create(op.get_bind(), checkfirst=True)

    op.create_table(
        "tenants",
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("slug", sa.String(length=200), nullable=False),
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
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("slug"),
    )
    op.create_index("ix_tenants_slug", "tenants", ["slug"], unique=True)

    default_tenant_id = uuid4()
    op.bulk_insert(
        sa.table(
            "tenants",
            sa.column("id", sa.Uuid()),
            sa.column("name", sa.String()),
            sa.column("slug", sa.String()),
        ),
        [
            {
                "id": default_tenant_id,
                "name": "Default Company",
                "slug": "default-company",
            }
        ],
    )

    op.add_column(
        "users",
        sa.Column(
            "role",
            role_enum,
            server_default="MEMBER",
            nullable=False,
        ),
    )
    op.execute(
        "UPDATE users SET role = CASE WHEN is_superuser THEN 'OWNER'::user_role "
        "ELSE 'MEMBER'::user_role END"
    )

    op.create_table(
        "user_tenant_access",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("role", role_enum, nullable=False),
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
        sa.UniqueConstraint("user_id", "tenant_id", name="uq_user_tenant_access_user_tenant"),
    )
    op.create_index("ix_user_tenant_access_user_id", "user_tenant_access", ["user_id"])
    op.create_index("ix_user_tenant_access_tenant_id", "user_tenant_access", ["tenant_id"])
    op.execute(
        sa.text(
            """
            INSERT INTO user_tenant_access (id, user_id, tenant_id, role)
            SELECT gen_random_uuid(), id, :tenant_id, role FROM users
            """
        ).bindparams(tenant_id=default_tenant_id)
    )

    op.create_table(
        "agent_scopes",
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("role", role_enum, nullable=False),
        sa.Column("allowed_agents", sa.JSON(), nullable=False),
        sa.Column("allowed_tools", sa.JSON(), nullable=False),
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
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "role", name="uq_agent_scopes_tenant_role"),
    )
    op.create_index("ix_agent_scopes_tenant_id", "agent_scopes", ["tenant_id"])

    role_access = {
        "OWNER": (["personal_assistant", "verification_agent"], ["web_search", "send_email"]),
        "ADMIN": (["personal_assistant", "verification_agent"], ["web_search", "send_email"]),
        "MANAGER": (["personal_assistant", "verification_agent"], ["web_search"]),
        "MEMBER": (["personal_assistant"], ["web_search"]),
        "VIEWER": ([], []),
    }
    scope_table = sa.table(
        "agent_scopes",
        sa.column("id", sa.Uuid()),
        sa.column("tenant_id", sa.Uuid()),
        sa.column("role", role_enum),
        sa.column("allowed_agents", sa.JSON()),
        sa.column("allowed_tools", sa.JSON()),
    )
    op.bulk_insert(
        scope_table,
        [
            {
                "id": uuid4(),
                "tenant_id": default_tenant_id,
                "role": role_name,
                "allowed_agents": allowed_agents,
                "allowed_tools": allowed_tools,
            }
            for role_name, (allowed_agents, allowed_tools) in role_access.items()
        ],
    )

    tenant_tables = (
        ("businesses", "tenant_id", False),
        ("conversations", "tenant_id", False),
        ("approvals", "tenant_id", False),
        ("audit_events", "tenant_id", False),
        ("agent_runs", "tenant_id", False),
        ("document_chunks", "tenant_id", False),
    )
    for table_name, column_name, _ in tenant_tables:
        op.add_column(table_name, sa.Column(column_name, sa.Uuid(), nullable=True))
        op.create_foreign_key(
            f"fk_{table_name}_tenant_id_tenants",
            table_name,
            "tenants",
            ["tenant_id"],
            ["id"],
            ondelete="CASCADE",
        )

    op.execute(
        sa.text("UPDATE businesses SET tenant_id = :tenant_id").bindparams(
            tenant_id=default_tenant_id
        )
    )
    op.execute(
        sa.text(
            """
            UPDATE conversations
            SET tenant_id = COALESCE(
                (SELECT tenant_id FROM businesses WHERE businesses.id = conversations.business_id),
                :tenant_id
            )
            """
        ).bindparams(tenant_id=default_tenant_id)
    )
    op.execute(
        """
        UPDATE approvals
        SET tenant_id = conversations.tenant_id
        FROM conversations
        WHERE approvals.conversation_id = conversations.id
        """
    )
    op.execute(
        sa.text(
            """
            UPDATE audit_events
            SET tenant_id = COALESCE(
                (SELECT tenant_id FROM businesses WHERE businesses.id = audit_events.business_id),
                :tenant_id
            )
            """
        ).bindparams(tenant_id=default_tenant_id)
    )
    op.execute(
        """
        UPDATE agent_runs
        SET tenant_id = conversations.tenant_id
        FROM conversations
        WHERE agent_runs.conversation_id = conversations.id
        """
    )
    op.execute(
        sa.text("UPDATE document_chunks SET tenant_id = :tenant_id").bindparams(
            tenant_id=default_tenant_id
        )
    )
    for table_name, column_name, _ in tenant_tables:
        op.alter_column(table_name, column_name, nullable=False)
        op.create_index(f"ix_{table_name}_tenant_id", table_name, [column_name])

    for table_name in _TENANT_TABLES:
        _create_tenant_rls(table_name)

    op.execute(
        """
        DO $$
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'bhairav_app') THEN
                EXECUTE 'CREATE ROLE bhairav_app NOLOGIN NOSUPERUSER NOBYPASSRLS';
            END IF;
            EXECUTE format('GRANT bhairav_app TO %I', current_user);
        END
        $$
        """
    )
    op.execute("GRANT USAGE ON SCHEMA public TO bhairav_app")
    op.execute(
        "GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE "
        "users, businesses, conversations, approvals, audit_events, agent_runs, "
        "document_chunks, voice_profiles, webauthn_credentials, tenants, "
        "user_tenant_access, agent_scopes TO bhairav_app"
    )
    op.execute(
        "GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO bhairav_app"
    )
    op.execute(
        "ALTER DEFAULT PRIVILEGES IN SCHEMA public "
        "GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO bhairav_app"
    )


def downgrade() -> None:
    for table_name in reversed(_TENANT_TABLES):
        if table_name == "agent_scopes":
            op.execute("ALTER TABLE agent_scopes DISABLE ROW LEVEL SECURITY")
            op.execute("ALTER TABLE agent_scopes NO FORCE ROW LEVEL SECURITY")
            op.execute("DROP POLICY IF EXISTS tenant_isolation ON agent_scopes")
            op.drop_index("ix_agent_scopes_tenant_id", table_name="agent_scopes")
            op.drop_table("agent_scopes")
            continue
        op.execute(f"ALTER TABLE {table_name} DISABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table_name} NO FORCE ROW LEVEL SECURITY")
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {table_name}")
        op.drop_index(f"ix_{table_name}_tenant_id", table_name=table_name)
        op.drop_constraint(
            f"fk_{table_name}_tenant_id_tenants",
            table_name,
            type_="foreignkey",
        )
        op.drop_column(table_name, "tenant_id")

    op.drop_index("ix_user_tenant_access_tenant_id", table_name="user_tenant_access")
    op.drop_index("ix_user_tenant_access_user_id", table_name="user_tenant_access")
    op.drop_table("user_tenant_access")
    op.drop_index("ix_tenants_slug", table_name="tenants")
    op.drop_table("tenants")
    op.drop_column("users", "role")
    postgresql.ENUM(*_ROLE_VALUES, name="user_role").drop(op.get_bind(), checkfirst=True)
