.PHONY: help install dev migrate test lint typecheck docker-up docker-down seed

COMPOSE_FILE := infra/docker-compose.yml
COMPOSE := docker compose --env-file .env -f $(COMPOSE_FILE)

help:
	@printf '%s\n' \
		'install      Install Python and web dependencies' \
		'dev          Start the local Docker Compose stack' \
		'migrate      Apply database migrations' \
		'test         Run API and web tests' \
		'lint         Run API and web linters' \
		'typecheck    Run API and web type checks' \
		'docker-up    Build and start the local stack' \
		'docker-down  Stop the local stack' \
		'seed         Load development seed data'

install:
	uv sync
	pnpm --dir apps/web install

dev: docker-up

migrate:
	uv run --project apps/api alembic -c apps/api/alembic.ini upgrade head

test:
	uv run --project apps/api pytest
	pnpm --dir apps/web test

lint:
	uv run --project apps/api ruff check .
	pnpm --dir apps/web lint

typecheck:
	uv run --project apps/api mypy .
	pnpm --dir apps/web typecheck

docker-up:
	$(COMPOSE) up --build

docker-down:
	$(COMPOSE) down

seed:
	uv run --project apps/api python -m app.seed
