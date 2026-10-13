UV := $(if $(shell command -v uv 2>/dev/null),uv,$(HOME)/.local/bin/uv)
PNPM := pnpm

.PHONY: help bootstrap install-backend install-frontend dev-backend dev-frontend \
	test test-backend test-frontend lint format up down logs compose-check clean \
	dev-review-backend \
	inspect-mbox extract-mbox split-vacancies \
	annotation-sample annotation-review annotation-review-fallback annotation-audit annotation-evaluate \
	freeze-split build-dataset install-suggestions skill-suggest skill-evaluate skill-export \
	training-sample build-training-dataset train-skill-suggest dataset-refresh-audit boundary-evaluate \
	boundary-benchmark

help:
	@echo "Temporal Skills Engine development commands"
	@echo "  make bootstrap      Install backend and frontend dependencies"
	@echo "  make dev-backend    Run FastAPI locally with reload"
	@echo "  make dev-frontend   Run Vite locally"
	@echo "  make dev-review-backend Run private review API on localhost only"
	@echo "  make test           Run all tests"
	@echo "  make lint           Run backend and frontend linters"
	@echo "  make up             Start the development stack"
	@echo "  make down           Stop the development stack"
	@echo "  make logs           Follow Compose logs"
	@echo "  make inspect-mbox   Inspect MBOX header aggregates"
	@echo "  make extract-mbox   Extract MBOX staging records"
	@echo "  make split-vacancies Split alerts into vacancy candidates"
	@echo "  make annotation-sample Create a private review sample"
	@echo "  make annotation-review Review the next sampled alert"
	@echo "  make annotation-review-fallback Review the next fallback alert"
	@echo "  make annotation-audit Count sampled email format cues (optional MBOX=...)"
	@echo "  make annotation-evaluate Score completed human labels"
	@echo "  make freeze-split    Freeze a private, untouched holdout (run once)"
	@echo "  make build-dataset   Export human-reviewed canonical vacancies and quality report"
	@echo "  make install-suggestions Install optional local GLiNER dependencies"
	@echo "  make skill-suggest   Generate private skill proposals (first run downloads checkpoint)"
	@echo "  make skill-evaluate Audit skill labels, score proposals and create a curation queue"
	@echo "  make skill-export   Freeze a private versioned skill annotation snapshot"
	@echo "  make training-sample Prepare training-only email review (optional TARGET=40)"
	@echo "  make build-training-dataset Combine verified development and training roles"
	@echo "  make train-skill-suggest Generate separate training-pool skill proposals"
	@echo "  make dataset-refresh-audit Rebuild privately and check existing skill labels (no replacement)"
	@echo "  make boundary-evaluate Compare revised splitting without changing frozen candidates"
	@echo "  make boundary-benchmark Freeze an offline development comparison (TARGET=16 CALIBRATION=4)"
	@echo "  make migrate         Apply application database migrations"
	@echo "  make import-vacancies Import verified canonical records idempotently"
	@echo "  make dev-engine-backend Run private extraction and review API with local model support"
	@echo "  make baseline-evaluate Compare dictionary, pretrained GLiNER and hybrid on manual dev labels"
	@echo "  make global-fetch    Download pinned public source audit inputs"
	@echo "  make global-audit    Audit Kaggle and OpenJobData and record the selection"
	@echo "  make global-freeze   Freeze complete historical months (START/END/MAX_POSTINGS optional)"
	@echo "  make global-import   Import the selected public corpus into PostgreSQL"
	@echo "  make global-extract  Resume batch extraction (METHOD=dictionary; optional LIMIT)"
	@echo "  make global-report   Export trends (optional ROLE/COUNTRY/BATCH_ID)"
	@echo "  make openjob-plan    Prepare a pinned, bounded multi-period coverage audit"
	@echo "  make openjob-fetch   Fetch checksum-verified files (PLAN required)"
	@echo "  make openjob-audit   Measure paired text/date/lifecycle coverage (PLAN required)"
	@echo "  make openjob-freeze  Freeze a separate sampled pilot (PLAN/START/END required)"

bootstrap: install-backend install-frontend

dataset-refresh-audit:
	./scripts/annotate.sh refresh-audit

boundary-evaluate:
	./scripts/annotate.sh evaluate-boundaries

boundary-benchmark:
	./scripts/annotate.sh benchmark-prepare --target $(or $(TARGET),16) --calibration $(or $(CALIBRATION),4) --seed $(or $(SEED),2026)

install-backend:
	cd backend && $(UV) sync --locked --all-groups

install-frontend:
	$(PNPM) --dir frontend install --frozen-lockfile

dev-backend:
	cd backend && $(UV) run uvicorn skillgap.api.main:app --reload --host 0.0.0.0 --port 8000

dev-frontend:
	$(PNPM) --dir frontend dev

dev-review-backend:
	cd backend && ANNOTATION_REVIEW_ENABLED=true $(UV) run uvicorn skillgap.api.main:app --reload --host 127.0.0.1 --port 8000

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

annotation-sample:
	./scripts/annotate.sh sample

annotation-review:
	./scripts/annotate.sh review

annotation-review-fallback:
	./scripts/annotate.sh review --stratum fallback

annotation-audit:
	./scripts/annotate.sh audit $(if $(MBOX),--mbox "$(MBOX)",)

annotation-evaluate:
	./scripts/annotate.sh evaluate

freeze-split:
	./scripts/annotate.sh freeze-split

build-dataset:
	./scripts/annotate.sh build-dataset $(if $(wildcard data/annotations/train_alert_labels.jsonl),--additional-labels data/annotations/train_alert_labels.jsonl,)

install-suggestions:
	cd backend && $(UV) sync --locked --extra suggestions

skill-suggest:
	HF_HOME="$(CURDIR)/models/artifacts/huggingface" HF_HUB_DISABLE_TELEMETRY=1 HF_HUB_DISABLE_XET=1 \
		TOKENIZERS_PARALLELISM=false $(UV) run --project backend --extra suggestions \
		python -m skillgap.annotation.cli suggest-skills $(if $(FORCE),--force,)

skill-evaluate:
	./scripts/annotate.sh evaluate-skills

skill-export:
	./scripts/annotate.sh export-skills

training-sample:
	./scripts/annotate.sh training-sample --target $(if $(TARGET),$(TARGET),20)

build-training-dataset:
	./scripts/annotate.sh build-dataset --additional-labels data/annotations/train_alert_labels.jsonl

train-skill-suggest:
	HF_HOME="$(CURDIR)/models/artifacts/huggingface" HF_HUB_DISABLE_TELEMETRY=1 HF_HUB_DISABLE_XET=1 \
		TOKENIZERS_PARALLELISM=false $(UV) run --project backend --extra suggestions \
		python -m skillgap.annotation.cli suggest-skills --partition train_pool \
		--output data/annotations/train_skill_suggestions.jsonl $(if $(FORCE),--force,)

clean:
	docker compose down --remove-orphans

.PHONY: migrate import-vacancies dev-engine-backend baseline-evaluate
migrate:
	cd backend && $(UV) run alembic upgrade head

import-vacancies:
	$(UV) run --project backend python -m skillgap.extraction.cli import

dev-engine-backend:
	cd backend && ANNOTATION_REVIEW_ENABLED=true EXTRACTION_WORKFLOW_ENABLED=true \
		HF_HUB_OFFLINE=1 TOKENIZERS_PARALLELISM=false $(UV) run --extra suggestions \
		uvicorn skillgap.api.main:app --reload --host 127.0.0.1 --port 8000

baseline-evaluate:
	HF_HUB_OFFLINE=1 TOKENIZERS_PARALLELISM=false $(UV) run --project backend --extra suggestions \
		python -m skillgap.extraction.cli evaluate

.PHONY: global-fetch global-audit global-freeze global-import global-extract global-report
global-fetch:
	$(UV) run --project backend python -m skillgap.market.cli fetch

global-audit:
	$(UV) run --project backend --extra global-data python -m skillgap.market.cli audit

global-freeze:
	$(UV) run --project backend python -m skillgap.market.cli freeze \
		--start $(or $(START),2024-07-01) --end $(or $(END),2026-07-01) \
		--max-postings $(or $(MAX_POSTINGS),10000)

global-import:
	$(UV) run --project backend python -m skillgap.market.cli import \
		$(if $(CORPUS),--corpus "$(CORPUS)",)

global-extract:
	HF_HUB_OFFLINE=1 TOKENIZERS_PARALLELISM=false $(UV) run --project backend \
		$(if $(filter gliner hybrid,$(or $(METHOD),dictionary)),--extra suggestions,) \
		python -m skillgap.market.cli extract --method $(or $(METHOD),dictionary) \
		$(if $(CORPUS_ID),--corpus-id "$(CORPUS_ID)",) $(if $(LIMIT),--limit "$(LIMIT)",)

global-report:
	$(UV) run --project backend python -m skillgap.market.cli report \
		$(if $(BATCH_ID),--batch-id "$(BATCH_ID)",) \
		$(if $(ROLE),--role "$(ROLE)",) $(if $(COUNTRY),--country "$(COUNTRY)",)

.PHONY: openjob-plan openjob-fetch openjob-audit openjob-freeze
openjob-plan:
	$(UV) run --project backend python -m skillgap.market.cli openjob-plan \
		$(foreach day,$(AUDIT_DATES),--audit-date $(day))

openjob-fetch:
	@test -n "$(PLAN)" || (echo "Supply PLAN=/path/to/plan.json" >&2; exit 2)
	$(UV) run --project backend python -m skillgap.market.cli openjob-fetch --plan "$(PLAN)" \
		--max-download-bytes $(or $(MAX_DOWNLOAD_BYTES),1200000000) \
		--max-file-bytes $(or $(MAX_FILE_BYTES),250000000)

openjob-audit:
	@test -n "$(PLAN)" || (echo "Supply PLAN=/path/to/plan.json" >&2; exit 2)
	$(UV) run --project backend --extra global-data python -m skillgap.market.cli openjob-audit \
		--plan "$(PLAN)"

openjob-freeze:
	@test -n "$(PLAN)" -a -n "$(START)" -a -n "$(END)" || \
		(echo "Supply PLAN, START and END (end exclusive)" >&2; exit 2)
	$(UV) run --project backend --extra global-data python -m skillgap.market.cli openjob-freeze \
		--plan "$(PLAN)" --start "$(START)" --end "$(END)" \
		--max-postings $(or $(MAX_POSTINGS),10000) \
		$(if $(filter 1,$(ALLOW_SAMPLED)),--allow-sampled,) \
		$(if $(filter 1,$(INCLUDE_ACTIVE)),--include-active,)
