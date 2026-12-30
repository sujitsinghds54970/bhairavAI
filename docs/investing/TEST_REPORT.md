# Investing Power Test Report

## Completed checks

- `uv sync --project apps/api --locked --python 3.12` — completed; checked 300 locked packages.
- `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 ../../.venv/bin/python -m pytest -q -p pytest_asyncio.plugin tests/test_investing_calculations.py tests/test_config_secret_files.py` from `apps/api` — **22 passed** under Python 3.12.
- `uv run --no-sync pyright src/core/config.py src/investing/domain/calculations.py` from `apps/api` — **0 errors, 0 warnings, 0 informations**.
- `uv run --no-sync ruff check src/core/config.py src/investing tests/test_investing_calculations.py tests/test_config_secret_files.py` from `apps/api` — passed.
- `docker compose --env-file .env -f infra/docker-compose.yml config --quiet` — passed; configuration only, no services started.
- Production Compose `config --quiet` with disposable `/dev/null` secret-file paths — passed; configuration only, no services started.
- `git diff --check` — passed; rerun before commit.

The same focused tests also passed under the default Python 3.14 installation
with two warnings because that global pytest setup does not recognize the
project's asyncio configuration options. The locked Python 3.12 environment
was used for the passing result above.

## Not verified

- Full API tests did not complete: default plugin startup stalled; a focused
  authentication/deployment/tenant regression run also exceeded its 180-second
  timeout. The initial global-environment collection was blocked by missing
  packages before the locked environment was prepared.
- Repository-wide Ruff reports a pre-existing import-order issue in
  `apps/api/src/db/models/__init__.py`; it was not changed as unrelated work.
- Frontend ESLint did not complete within 120 seconds. The TypeScript command
  remained stalled and was stopped; no frontend files were changed.
- Frontend production build.
- Application startup, browser interactions, backup restore, migrations, RLS,
  worker recovery, streaming, or tenant isolation.
- Windows runtime compatibility.
- Production deployment or any live market/broker connection.

No failed test was suppressed or reported as passed. Update this report with
actual final commands and results before treating the milestone as complete.
