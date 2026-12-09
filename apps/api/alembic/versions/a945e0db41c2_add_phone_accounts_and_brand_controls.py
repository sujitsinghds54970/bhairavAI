"""Add phone accounts and branding controls.

Revision ID: a945e0db41c2
Revises: 41a2c9d7e603
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "a945e0db41c2"
down_revision: str | None = "41a2c9d7e603"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.alter_column("users", "email", existing_type=sa.String(length=320), nullable=True)
    op.add_column("users", sa.Column("phone_number", sa.String(length=16), nullable=True))
    op.create_unique_constraint("uq_users_phone_number", "users", ["phone_number"])

    op.add_column("brand_settings", sa.Column("logo_url", sa.String(length=2000)))
    op.add_column("brand_settings", sa.Column("favicon_url", sa.String(length=2000)))
    op.add_column(
        "brand_settings",
        sa.Column(
            "allow_public_paid_models",
            sa.Boolean(),
            server_default=sa.false(),
            nullable=False,
        ),
    )
    op.add_column(
        "brand_settings",
        sa.Column("require_phone_otp", sa.Boolean(), nullable=True),
    )

    op.execute("GRANT SELECT ON TABLE users, social_identities TO bhairav_auth")
    op.execute("GRANT CREATE ON SCHEMA public TO bhairav_auth")
    op.execute("GRANT bhairav_auth TO CURRENT_USER")
    op.execute("SET ROLE bhairav_auth")
    op.execute(
        """
        CREATE FUNCTION public.bhairav_auth_user_by_public_identifier(p_identifier text)
        RETURNS SETOF public.users
        LANGUAGE sql
        SECURITY DEFINER
        SET search_path = pg_catalog, public
        AS $$
            SELECT users.*
            FROM public.users
            WHERE users.role::text = 'MEMBER'
              AND (
                lower(coalesce(users.email, '')) = lower(p_identifier)
                OR lower(coalesce(users.username, '')) = lower(p_identifier)
                OR users.phone_number = p_identifier
              )
            ORDER BY users.created_at
            LIMIT 2
        $$
        """
    )
    op.execute(
        """
        CREATE FUNCTION public.bhairav_owner_list_public_users()
        RETURNS TABLE(
            user_id uuid,
            email text,
            phone_number text,
            username text,
            full_name text,
            signup_method text,
            created_at timestamptz,
            is_active boolean
        )
        LANGUAGE sql
        SECURITY DEFINER
        SET search_path = pg_catalog, public
        AS $$
            SELECT
                users.id,
                users.email,
                users.phone_number,
                users.username,
                users.full_name,
                coalesce(
                    (
                        SELECT identities.provider
                        FROM public.social_identities AS identities
                        WHERE identities.user_id = users.id
                        ORDER BY identities.created_at
                        LIMIT 1
                    ),
                    CASE
                        WHEN users.phone_number IS NOT NULL AND users.email IS NULL
                            THEN 'phone'
                        ELSE 'email'
                    END
                ),
                users.created_at,
                users.is_active
            FROM public.users
            WHERE users.role::text IN ('MEMBER', 'PUBLIC')
            ORDER BY users.created_at DESC
        $$
        """
    )
    op.execute("RESET ROLE")
    op.execute("REVOKE CREATE ON SCHEMA public FROM bhairav_auth")
    op.execute("REVOKE bhairav_auth FROM CURRENT_USER")
    op.execute(
        "REVOKE ALL ON FUNCTION public.bhairav_auth_user_by_public_identifier(text) FROM PUBLIC"
    )
    op.execute(
        "REVOKE ALL ON FUNCTION public.bhairav_owner_list_public_users() FROM PUBLIC"
    )
    op.execute(
        "GRANT EXECUTE ON FUNCTION public.bhairav_auth_user_by_public_identifier(text) "
        "TO bhairav_app"
    )
    op.execute(
        "GRANT EXECUTE ON FUNCTION public.bhairav_owner_list_public_users() TO bhairav_app"
    )


def downgrade() -> None:
    op.execute(
        "DROP FUNCTION public.bhairav_owner_list_public_users(), "
        "public.bhairav_auth_user_by_public_identifier(text)"
    )
    op.drop_column("brand_settings", "require_phone_otp")
    op.drop_column("brand_settings", "allow_public_paid_models")
    op.drop_column("brand_settings", "favicon_url")
    op.drop_column("brand_settings", "logo_url")
    op.drop_constraint("uq_users_phone_number", "users", type_="unique")
    op.drop_column("users", "phone_number")
    op.alter_column("users", "email", existing_type=sa.String(length=320), nullable=False)
