# Production Owner Account

## Owner profile settings

After signing in as the OWNER, open **Profile settings** from the workspace
sidebar or visit `/owner/profile`. The page supports updating the account email
and unique username, changing the password after verifying the current
password, and registering a device passkey. Owner settings remain available at
`/owner/settings`.

The API's `41a2c9d7e603` migration adds the nullable unique `users.username`
field. Apply migrations before using the profile page:

```bash
cd /home/ubuntu/Bhairav-AI
docker compose -f docker-compose.prod.yml run --rm --no-deps api alembic upgrade head
```

## Emergency Owner password reset

The reset tool selects a user whose database role is `OWNER`, hashes the
replacement with Argon2, and requires a database role with superuser or
`BYPASSRLS` privileges. With the production API service running, execute it
interactively so the password is not echoed:

```bash
cd /home/ubuntu/Bhairav-AI
docker compose -f docker-compose.prod.yml exec api python scripts/reset_owner_password.py
```

If more than one Owner account exists, select the intended account explicitly:

```bash
docker compose -f docker-compose.prod.yml exec api \
  python scripts/reset_owner_password.py --email owner@example.com
```

The command prompts for the new password twice. Choose a unique temporary
password and change it again from Profile settings after signing in. Do not put
passwords in shell arguments, command history, or deployment logs.

## Google OAuth callback

For the production NextAuth Google provider, configure this exact authorized
redirect URI in Google Cloud Console:

```text
https://bhairavai.in/api/auth/callback/google
```

The authorized JavaScript origin is:

```text
https://bhairavai.in
```
