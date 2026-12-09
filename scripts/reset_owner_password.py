import argparse
import asyncio
import sys
from getpass import getpass
from pathlib import Path

import asyncpg
from sqlalchemy.engine import make_url

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
API_ROOT = (
    REPOSITORY_ROOT / "apps" / "api"
    if (REPOSITORY_ROOT / "apps" / "api" / "src").is_dir()
    else REPOSITORY_ROOT
)
sys.path.insert(0, str(API_ROOT))


async def reset_owner_password(email: str | None, password: str) -> str:
    from src.core.config import get_settings  # type: ignore[reportMissingImports]
    from src.services.auth_service import hash_password  # type: ignore[reportMissingImports]

    settings = get_settings()
    dsn = make_url(settings.database_url).set(drivername="postgresql").render_as_string(
        hide_password=False
    )
    connection = await asyncpg.connect(dsn)
    try:
        privileges = await connection.fetchrow(
            """
            SELECT role.rolsuper, role.rolbypassrls
            FROM pg_roles AS role
            WHERE role.rolname = current_user
            """
        )
        if privileges is None or not (privileges["rolsuper"] or privileges["rolbypassrls"]):
            raise RuntimeError(
                "The database role must be a superuser or have BYPASSRLS "
                "to reset an Owner password."
            )

        if email is None:
            owners = await connection.fetch(
                """
                SELECT id, email
                FROM public.users
                WHERE role::text = 'OWNER'
                ORDER BY created_at
                """
            )
        else:
            owners = await connection.fetch(
                """
                SELECT id, email
                FROM public.users
                WHERE role::text = 'OWNER' AND email = $1
                """,
                email.casefold().strip(),
            )
        if len(owners) != 1:
            if len(owners) > 1:
                accounts = ", ".join(owner["email"] for owner in owners)
                raise RuntimeError(
                    f"Multiple Owner accounts exist ({accounts}); rerun with --email."
                )
            raise RuntimeError("No matching active Owner account was found.")

        password_hash = await hash_password(password)
        updated_email = await connection.fetchval(
            """
            UPDATE public.users
            SET password_hash = $1, updated_at = now()
            WHERE id = $2 AND role::text = 'OWNER'
            RETURNING email
            """,
            password_hash,
            owners[0]["id"],
        )
        if updated_email is None:
            raise RuntimeError("The Owner account changed during password reset.")
        return updated_email
    finally:
        await connection.close()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Set a new Argon2 password for exactly one OWNER account."
    )
    parser.add_argument("--email", help="Select an Owner by email if multiple exist.")
    parser.add_argument(
        "--password-stdin",
        action="store_true",
        help="Read the new password and confirmation from standard input.",
    )
    args = parser.parse_args()

    if args.password_stdin:
        password = sys.stdin.readline().rstrip("\r\n")
        confirmation = sys.stdin.readline().rstrip("\r\n")
        if not password or not confirmation:
            raise SystemExit("Password and confirmation are required on standard input.")
    else:
        password = getpass("New owner password (12–256 characters): ")
        confirmation = getpass("Confirm new owner password: ")
    if not 12 <= len(password) <= 256:
        raise SystemExit("Password must contain between 12 and 256 characters.")
    if password != confirmation:
        raise SystemExit("Passwords do not match.")

    email = asyncio.run(reset_owner_password(args.email, password))
    print(f"Password updated for Owner account {email}.")


if __name__ == "__main__":
    main()
