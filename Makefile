UV := $(if $(shell command -v uv 2>/dev/null),uv,$(HOME)/.local/bin/uv)
PNPM := pnpm

.PHONY: help bootstrap install-backend install-frontend dev-backend dev-frontend \
	test test-backend test-frontend lint format up down logs compose-check clean

help:
	@echo "Temporal Skills Engine development commands"
	@echo "  make bootstrap      Install backend and frontend dependencies"
	@echo "  make dev-backend    Run FastAPI locally with reload"
	@echo "  make dev-frontend   Run Vite locally"
	@echo "  make test           Run all tests"
	@echo "  make lint           Run backend and frontend linters"
	@echo "  make up             Start the development stack"
	@echo "  make down           Stop the development stack"
	@echo "  make logs           Follow Compose logs"

bootstrap: install-backend install-frontend

install-backend:
	cd backend && $(UV) sync --locked --all-groups

install-frontend:
	$(PNPM) --dir frontend install --frozen-lockfile

dev-backend:
	cd backend && $(UV) run uvicorn skillgap.api.main:app --reload --host 0.0.0.0 --port 8000

dev-frontend:
	$(PNPM) --dir frontend dev

test: test-backend test-frontend

test-backend:
	cd backend && $(UV) run pytest

test-frontend:
	$(PNPM) --dir frontend test --run

lint:
	cd backend && $(UV) run ruff check .
	cd backend && $(UV) run mypy src
	$(PNPM) --dir frontend lint

format:
	cd backend && $(UV) run ruff format .
	$(PNPM) --dir frontend format

up:
	docker compose up --build -d

down:
	docker compose down

logs:
	docker compose logs -f

compose-check:
	docker compose config --quiet

clean:
	docker compose down --remove-orphans
