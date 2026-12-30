# Investing Power Security Report

Assessment date: 2026-12-30
Scope: static source/configuration review and local-only configuration checks.

## Changes made

- Production Compose no longer embeds database username/password defaults or a
  passwordless Redis URL. It requires external secret files for the application
  database URL, Redis URL, PostgreSQL password, and Redis ACL.
- The API settings loader supports `DATABASE_URL_FILE` and `REDIS_URL_FILE`.
  Connection URLs are excluded from settings representations, and Pydantic
  validation errors hide input values.
- Production PostgreSQL database name and user are required deployment
  variables. Operators must use a least-privilege application role and ensure
  the URL and database initialization settings agree.
- Local Compose API, web, PostgreSQL, and Redis host ports bind to loopback
  rather than all host interfaces. The local database password is required
  instead of defaulting in Compose.
- `make docker-up` and `make docker-down` explicitly load the root `.env`.
- `infra/secrets/` is Git-ignored.

Production deployment configuration requires the following variable names:

- `PROD_DATABASE_URL_FILE`
- `PROD_REDIS_URL_FILE`
- `PROD_POSTGRES_PASSWORD_FILE`
- `PROD_REDIS_ACL_FILE`
- `PROD_POSTGRES_DB`
- `PROD_POSTGRES_USER`

The application container reads the mounted URL files through
`DATABASE_URL_FILE` and `REDIS_URL_FILE`. The secret files must be provisioned
outside Git with restrictive permissions. The Redis ACL must disable the
default account and grant only the commands required by the application.
The API validates Redis URL schemes as `redis://` or `rediss://`.
`rediss://` can be used for a separately hosted Redis service; TLS has not been
configured or verified for the internal Compose Redis service.

## Remaining release blockers

- Database backup, disposable restore, integrity, record-count, and tenant
  isolation checks were not performed. No database was modified.
- The database application's effective role privileges and existing RLS
  behavior were not runtime-verified.
- Secret file provisioning, Redis ACL parsing/permissions, authenticated
  Redis connections, and production Compose startup were not tested.
- A deployment still using the former embedded Compose credentials requires
  explicit operator configuration before it can use the updated production
  Compose file. No credential rotation or production operation was performed.
- Existing local Redis remains configured for local development without ACL
  authentication; its published port is now loopback-only. Do not treat this
  as production configuration.
- No production access or deployment occurred. Production network isolation,
  backup/recovery, monitoring, and deployment protections remain unverified.

## Investment boundary

No investment API, database model, worker, market-data connection, brokerage
integration, order execution, or real-money trading capability was added.
Financial calculations are deterministic local functions only and do not
override authorization or risk policies.
