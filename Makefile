UV := $(if $(shell command -v uv 2>/dev/null),uv,$(HOME)/.local/bin/uv)
PNPM := pnpm

.PHONY: help bootstrap install-backend install-frontend dev-backend dev-frontend \
	test test-backend test-frontend lint format up down logs compose-check clean \
	inspect-mbox extract-mbox split-vacancies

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
	@echo "  make inspect-mbox   Inspect MBOX header aggregates"
	@echo "  make extract-mbox   Extract MBOX staging records"
	@echo "  make split-vacancies Split alerts into vacancy candidates"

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

inspect-mbox:
	@test -n "$(MBOX)" || (echo "Usage: make inspect-mbox MBOX=/path/to/archive.mbox" >&2; exit 2)
	./scripts/import_mbox.sh inspect --input "$(MBOX)"

extract-mbox:
	@test -n "$(MBOX)" || (echo "Usage: make extract-mbox MBOX=/path/to/archive.mbox [LIMIT=20]" >&2; exit 2)
	./scripts/import_mbox.sh extract --input "$(MBOX)" \
		--output data/staging/job_alert_emails.jsonl $(if $(LIMIT),--limit "$(LIMIT)",)

split-vacancies:
	./scripts/import_mbox.sh split \
		--input data/staging/job_alert_emails.jsonl \
		--output data/processed/vacancy_candidates.jsonl \
		--quarantine data/staging/quarantined_email_alerts.jsonl \
		--review data/processed/vacancy_review_issues.jsonl

clean:
	docker compose down --remove-orphans
