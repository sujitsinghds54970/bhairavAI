# Investing Power Baseline Report

Assessment date: 2026-12-30
Repository: `https://github.com/sujitsinghds54970/bhairavAI.git`
Initial commit: `b9a87a304e226fd1b4bd30da61992fd37c45e197`

## Repository and machine

- Host: macOS 27.2, Apple Silicon (`arm64`); Docker reports `aarch64`.
- Initial branch: `dev/mac-to-windows-handoff`.
- Initial local/remote history comparison after fetch: `0` ahead, `0` behind.
- Work branch created from the verified initial commit:
  `feature/bhairav-investing-power`.
- The worktree initially contained six untracked duplicate files whose names
  contain `2`. They were preserved and must not be staged as part of this work.
- Git 2.50.1, uv 0.13.6, Python 3.14.6 default, Python 3.12.14 installed,
  Node.js 24.14.0, Docker 29.7.2. The project requires Python 3.12 or newer.
- `pnpm` is not on `PATH`; existing web dependencies and local ESLint/TypeScript
  executables are present under `apps/web/node_modules`.
- Root `.env` and `apps/api/.env` exist. Their contents were not displayed or
  copied into this report.

## Existing local services

Docker showed existing PostgreSQL and Redis containers, including database
containers bound to host ports 5433, 5434, and 55441. These containers and their
volumes were not started, stopped, queried, migrated, backed up, or modified.
No API or web container was running. A host listener was not present on port
5432, which is the database port configured in the root environment file.

The local application was not started: the environment targets and existing
services did not establish a safe, verified application database target.
No migration or database operation was performed.

## Reference documents

- `docs/WINDOWS_DEVELOPMENT_SETUP.md` exists.
- The standalone Project Bible and original Windows blueprint were not found in
  the workspace.
- The prior architecture audit was available in session storage, not tracked
  project documentation.
- `AGENTS.md`, `README.md`, dependency manifests, Compose files, migrations,
  frontend navigation, and test files were inspected.

## Baseline verification

The initial full API test collection could not run because the default Python
environment lacked project dependencies. The locked API environment was
subsequently prepared for validation; final test outcomes are recorded in
[`TEST_REPORT.md`](./TEST_REPORT.md).

Production was not accessed or deployed. Windows runtime compatibility was not
tested. No GitHub Actions workflow directory exists in the checkout; remote
deployment settings were not independently verified.
