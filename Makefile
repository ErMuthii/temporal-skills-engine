UV := $(if $(shell command -v uv 2>/dev/null),uv,$(HOME)/.local/bin/uv)
PNPM := pnpm

.PHONY: help bootstrap install-backend install-frontend dev-backend dev-frontend \
	test test-backend test-frontend lint format up down logs compose-check clean \
	dev-review-backend \
	inspect-mbox extract-mbox split-vacancies \
	annotation-sample annotation-review annotation-review-fallback annotation-audit annotation-evaluate \
	freeze-split build-dataset install-suggestions skill-suggest skill-evaluate skill-export \
	training-sample build-training-dataset train-skill-suggest dataset-refresh-audit boundary-evaluate \
	boundary-benchmark install-role-model role-pilot-score role-pilot-evaluate role-corpus-preview \
	onet-stage skill-test-sample skill-test-export candidate-discover candidate-triage candidate-promote \
	vocab-harvest vocab-discover vocab-triage vocab-record vocab-measure explain-compare \
	silver-label extractor-data extractor-train extractor-eval silver-chat-export silver-chat-import \
	curriculum-analyze eligibility-train eligibility-audit extractor-bundle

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
	@echo "  make global-import-sidecar Import a complete cloud dictionary sidecar"
	@echo "  make global-extract  Resume batch extraction (METHOD=dictionary; optional LIMIT)"
	@echo "  make global-report   Export trends (optional ROLE/COUNTRY/BATCH_ID)"
	@echo "  make global-warm-reports Cache trends, skill sets, skill pairs and role profiles"
	@echo "  make vocab-register     Store a batch vocabulary snapshot for CV matching (TAXONOMY=...)"
	@echo "  make cooccurrence-eval  Check learn-alongside suggestions against popularity (hit@5)"
	@echo "  make roles-assign       Assign specific roles from titles (RULES_ONLY=1 skips JobBERT)"
	@echo "  make nearest-eval       Compare nearest-profile and logistic-regression pathway guesses"
	@echo "  make pathway-model      Train the per-request pathway classifier for a batch"
	@echo "  make cv-eval            Score the CV model on labelled CVs (LABELS, BATCH_ID)"
	@echo "  make tech-filter-label  Groq labels for a mixed raw-source sample (SAMPLE)"
	@echo "  make tech-filter-train  Train the broad CPU eligibility filter (SAMPLE, LABELS)"
	@echo "  make tech-filter-chat-export Pasteable eligibility batches (SAMPLE; optional LABELS, PER_BATCH, LIMIT, AGAIN=1)"
	@echo "  make tech-filter-chat-import Import eligibility chat replies (SAMPLE, MODEL_NAME; optional LABELS)"
	@echo "  make tech-filter-policy Choose a recall-oriented cutoff (MODEL_DIR, SAMPLE, LABELS)"
	@echo "  make tech-filter-archive Resume raw archive filtering (MODEL_DIR, POLICY, PLAN; optional MAX_FILES)"
	@echo "  make openjob-plan    Prepare a pinned, bounded multi-period coverage audit"
	@echo "  make openjob-fetch   Fetch checksum-verified files (PLAN required)"
	@echo "  make openjob-audit   Measure paired text/date/lifecycle coverage (PLAN required)"
	@echo "  make openjob-freeze  Freeze a separate sampled pilot (PLAN/START/END required)"
	@echo "  make colab-package   Build a private-data-free runtime ZIP and matching notebook"
	@echo "  make install-role-model Install optional JobBERT-v2 title matching dependencies"
	@echo "  make role-pilot-score Score a frozen eligibility sample (SAMPLE_DIR/OUTPUT required)"
	@echo "  make role-pilot-evaluate Evaluate reviewed pilot labels (SAMPLE_DIR/PREDICTIONS/REVIEWS required)"
	@echo "  make role-corpus-preview Smoke-test a bounded accepted-corpus batch (CORPUS_DIR/OUTPUT required)"
	@echo "  make onet-stage     Stage pinned O*NET 31.0 Software Skills candidates (ONET_XLSX required)"
	@echo "  make skill-test-sample Freeze a new disjoint extraction test sample (DEV_SAMPLE_DIR/CORPUS_DIR required)"
	@echo "  make skill-test-export Export one completed batch for the untouched test sample (SAMPLE_DIR/BATCH_ID required)"
	@echo "  make candidate-discover Rank pinned O*NET examples in non-test corpus (optional LIMIT)"
	@echo "  make candidate-triage Dry-run name-only Groq vocabulary triage; SEND=1 sends names only"
	@echo "  make candidate-promote Build a new immutable taxonomy from saved admin decisions"
	@echo "  make silver-label    Dry-run silver labelling for TRAINING data (PROVIDER=groq|anthropic); SEND=1 sends text"
	@echo "  make silver-chat-export Write pasteable batches of unlabelled postings (RUN_DIR; PER_BATCH, LIMIT, AGAIN=1)"
	@echo "  make silver-chat-import Validate saved chat replies and store the labels (RUN_DIR, MODEL_NAME)"
	@echo "  make curriculum-analyze Compare course outlines with job postings (COURSES_DIR; ROLE, SEMANTIC=1)"
	@echo "  make eligibility-train Train and score the role-eligibility classifier (SILVER_RUNS, OUTPUT_DIR)"
	@echo "  make eligibility-audit List postings the classifier questions (MODEL, OUTPUT, SILVER_RUNS)"
	@echo "  make extractor-data  Build GLiNER training windows from silver runs (SILVER_RUNS, DEV_SAMPLE_DIRS)"
	@echo "  make extractor-bundle Package a dataset + notebook for a Colab GPU run (DATASET_DIR; DEV_SAMPLE_DIR)"
	@echo "  make extractor-train Fine-tune GLiNER on a built dataset (DATASET_DIR, OUTPUT_DIR; use a GPU)"
	@echo "  make extractor-eval  Score extractors on human gold labels (SAMPLE_DIR; DICTIONARY=1, MODELS='name=path')"

onet-stage:
	@test -n "$(ONET_XLSX)" || (echo "Set ONET_XLSX=/path/to/Software Skills.xlsx" >&2; exit 2)
	cd backend && $(UV) run python -m skillgap.market.onet_vocab \
		--source "$(abspath $(ONET_XLSX))" \
		--output-root "$(abspath data/processed/onet_candidates)"

skill-test-sample:
	@test -n "$(DEV_SAMPLE_DIR)" && test -n "$(CORPUS_DIR)" || (echo "Set DEV_SAMPLE_DIR and CORPUS_DIR" >&2; exit 2)
	@test -d "$(DEV_SAMPLE_DIR)" || (echo "DEV_SAMPLE_DIR must be an absolute existing directory" >&2; exit 2)
	cd backend && $(UV) run python -m skillgap.market.cloud_cli sample \
		--drive-root "$(abspath data/processed/skill_test_samples)" \
		--corpus "$(abspath $(CORPUS_DIR))" \
		--exclude-sample-dir "$(DEV_SAMPLE_DIR)" \
		--sample-count "$(or $(COUNT),200)" --seed untouched-skill-test-v1

skill-test-export:
	@test -n "$(SAMPLE_DIR)" && test -n "$(BATCH_ID)" || (echo "Set SAMPLE_DIR and BATCH_ID" >&2; exit 2)
	cd backend && $(UV) run python -m skillgap.market.eval_export \
		--sample-dir "$(abspath $(SAMPLE_DIR))" --batch-id "$(BATCH_ID)"

candidate-discover:
	cd backend && $(UV) run python -m skillgap.market.candidate_discovery \
		--corpus "$(abspath data/processed/global_corpora/1609fe83ad48a23bd13938cc096b7af6b919b4ceef21873d0643fdfe14cd7a15)" \
		--stage "$(abspath data/processed/onet_candidates/onet-software-31.0-9875a87371c8)" \
		--test-sample "$(abspath data/processed/skill_test_samples/evaluations/5e1003fe71add33dafb0411172828e76fd9816dcbafdd71c372f854b8d66ecdd)" \
		--output-root "$(abspath data/processed/candidate_discovery)" \
		$(if $(LIMIT),--limit "$(LIMIT)",)

candidate-triage:
	cd backend && $(UV) run python -m skillgap.market.candidate_llm \
		--discovery-root "$(abspath data/processed/candidate_discovery)" \
		--output-root "$(abspath data/processed/candidate_triage)" \
		--min-postings "$(or $(MIN_POSTINGS),100)" \
		--max-candidates "$(or $(MAX_CANDIDATES),24)" \
		--offset "$(or $(OFFSET),0)" \
		--batch-size "$(or $(BATCH_SIZE),20)" \
		$(if $(SEND),--send,)

candidate-promote:
	cd backend && $(UV) run python -m skillgap.market.candidate_promotion \
		--discovery-root "$(abspath data/processed/candidate_discovery)" \
		--output-root "$(abspath data/processed/vocabulary_versions)" \
		$(foreach root,$(EXTRA_DISCOVERY_ROOTS),--discovery-root "$(abspath $(root))")

# Open-vocabulary expansion: local GLiNER harvest, full-corpus counts, Groq triage, recording.
# Evaluation samples are excluded at every stage; recorded Groq decisions are provisional.
VOCAB_ROOT ?= data/processed/vocabulary_expansion
VOCAB_EXCLUDE = --exclude-sample-dir "$(abspath $(SILVER_TEST_SAMPLE_DIR))" \
	$(foreach dir,$(wildcard data/processed/skill_dev_samples/evaluations/*),--exclude-sample-dir "$(abspath $(dir))")
VOCAB_ONET = --onet-discovery-root "$(abspath data/processed/candidate_discovery)"

vocab-harvest:
	cd backend && HF_HUB_OFFLINE=1 TOKENIZERS_PARALLELISM=false $(UV) run --extra suggestions \
		python -m skillgap.market.vocabulary_expansion harvest \
		--corpus "$(abspath $(SILVER_CORPUS_DIR))" $(VOCAB_EXCLUDE) \
		--output-root "$(abspath $(VOCAB_ROOT))" --count "$(or $(COUNT),5000)"

vocab-discover:
	@test -n "$(HARVEST)" || (echo "Set HARVEST=$(VOCAB_ROOT)/harvest/<id>" >&2; exit 2)
	cd backend && $(UV) run python -m skillgap.market.vocabulary_expansion discover \
		--corpus "$(abspath $(SILVER_CORPUS_DIR))" $(VOCAB_EXCLUDE) \
		--harvest "$(abspath $(HARVEST))" --silver-root "$(abspath data/processed/silver_labels)" \
		$(VOCAB_ONET) --output-root "$(abspath $(VOCAB_ROOT))" \
		--min-postings "$(or $(MIN_POSTINGS),20)"

vocab-triage:
	cd backend && $(UV) run python -m skillgap.market.vocabulary_triage triage \
		--discovery-root "$(abspath $(VOCAB_ROOT))/discovery" $(VOCAB_ONET) \
		--output-root "$(abspath $(VOCAB_ROOT))/triage" \
		$(if $(MAX_CANDIDATES),--max-candidates "$(MAX_CANDIDATES)",) \
		$(if $(TOKEN_BUDGET),--token-budget "$(TOKEN_BUDGET)",) $(if $(SEND),--send,)

vocab-record:
	@test -n "$(TRIAGE)" || (echo "Set TRIAGE=$(VOCAB_ROOT)/triage/<plan-id>" >&2; exit 2)
	cd backend && $(UV) run python -m skillgap.market.vocabulary_triage record \
		--discovery-root "$(abspath $(VOCAB_ROOT))/discovery" $(VOCAB_ONET) \
		--triage-dir "$(abspath $(TRIAGE))" $(if $(WRITE),--write,)

# The automated cycle: fine-tuned harvest, discovery against the current vocabulary, Wikidata
# hints, then (SEND=1) Groq triage and (WRITE=1) provisional decisions, an audit sample and a
# promoted vocabulary. BASE is the vocabulary the cycle extends; after a promoted cycle, add its
# discovery root to PRIOR_CYCLES for the next one.
VOCAB_CYCLE_ROOT := data/processed/vocabulary_cycles
VOCAB_MODEL ?= models/artifacts/extractor-v1/results/a0c77ccc362c/final
vocab-cycle:
	@test -n "$(BASE)" || (echo "Set BASE=data/processed/vocabulary_versions/<id>/taxonomy.json" >&2; exit 2)
	cd backend && env -u SKILL_TAXONOMY_FILE HF_HUB_OFFLINE=1 TOKENIZERS_PARALLELISM=false \
		$(UV) run --extra suggestions python -m skillgap.market.vocabulary_cycle run \
		--corpus "$(abspath $(SILVER_CORPUS_DIR))" $(VOCAB_EXCLUDE) \
		--base-taxonomy "$(abspath $(BASE))" \
		--prior-root "$(abspath data/processed/candidate_discovery)" \
		--prior-root "$(abspath $(VOCAB_ROOT))/discovery" \
		$(foreach root,$(PRIOR_CYCLES),--prior-root "$(abspath $(root))") \
		--silver-root "$(abspath data/processed/silver_labels)" \
		--onet-root "$(abspath data/processed/candidate_discovery)" \
		--output-root "$(abspath $(VOCAB_CYCLE_ROOT))" \
		--versions-root "$(abspath data/processed/vocabulary_versions)" \
		--model-path "$(abspath $(VOCAB_MODEL))" \
		$(if $(BASE_LINKS),--base-links "$(abspath $(BASE_LINKS))",) \
		--count "$(or $(COUNT),2000)" $(if $(MAX_CANDIDATES),--max-candidates "$(MAX_CANDIDATES)",) \
		$(if $(TOKEN_BUDGET),--token-budget "$(TOKEN_BUDGET)",) \
		$(if $(SEND),--send,) $(if $(WRITE),--write,)

# Precision of the automatic decisions from the audit verdicts recorded so far.
vocab-audit-report:
	@test -n "$(CYCLE)" || (echo "Set CYCLE=$(VOCAB_CYCLE_ROOT)/<cycle-id>" >&2; exit 2)
	cd backend && $(UV) run python -m skillgap.market.vocabulary_cycle audit-report \
		--cycle "$(abspath $(CYCLE))"

vocab-measure:
	cd backend && $(UV) run python -m skillgap.market.vocabulary_expansion measure \
		--silver-root "$(abspath data/processed/silver_labels)" \
		$(foreach file,$(TAXONOMIES),--taxonomy "$(abspath $(file))")

SILVER_CORPUS_DIR ?= data/processed/global_corpora/1609fe83ad48a23bd13938cc096b7af6b919b4ceef21873d0643fdfe14cd7a15
SILVER_TEST_SAMPLE_DIR ?= data/processed/skill_test_samples/evaluations/5e1003fe71add33dafb0411172828e76fd9816dcbafdd71c372f854b8d66ecdd

# The untouched test sample is always excluded; add every development sample you label with
# DEV_SAMPLE_DIRS="/abs/path/one /abs/path/two" so no evaluation posting becomes training data.
silver-label:
	cd backend && $(UV) run python -m skillgap.market.silver_labels \
		--corpus "$(abspath $(SILVER_CORPUS_DIR))" \
		--output-root "$(abspath data/processed/silver_labels)" \
		--exclude-sample-dir "$(abspath $(SILVER_TEST_SAMPLE_DIR))" \
		$(foreach dir,$(DEV_SAMPLE_DIRS),--exclude-sample-dir "$(abspath $(dir))") \
		--count "$(or $(COUNT),300)" --seed "$(or $(SEED),silver-train-v1)" \
		--provider "$(or $(PROVIDER),groq)" --max-chars "$(or $(MAX_CHARS),20000)" \
		$(if $(MODEL),--model "$(MODEL)",) $(if $(WORKERS),--workers "$(WORKERS)",) \
		$(if $(TOKEN_BUDGET),--token-budget "$(TOKEN_BUDGET)",) \
		$(if $(EFFORT),--effort "$(EFFORT)",) $(if $(SEND),--send,)

silver-chat-export:
	@test -n "$(RUN_DIR)" || (echo "Set RUN_DIR=data/processed/silver_labels/<plan-id>" >&2; exit 2)
	cd backend && $(UV) run python -m skillgap.market.silver_chat export \
		--corpus "$(abspath $(SILVER_CORPUS_DIR))" --run-dir "$(abspath $(RUN_DIR))" \
		--per-batch "$(or $(PER_BATCH),4)" $(if $(LIMIT),--limit "$(LIMIT)",) $(if $(AGAIN),--again,)

silver-chat-import:
	@test -n "$(RUN_DIR)" && test -n "$(MODEL_NAME)" || (echo "Set RUN_DIR and MODEL_NAME=\"ChatGPT\"" >&2; exit 2)
	cd backend && $(UV) run python -m skillgap.market.silver_chat import \
		--corpus "$(abspath $(SILVER_CORPUS_DIR))" --run-dir "$(abspath $(RUN_DIR))" \
		--model-name "$(MODEL_NAME)"

ELIGIBILITY_GOLD_DIR ?= data/processed/eligibility_review/0ddff44c405085ed6d4cff56454698f8c5bbe70470c83fedcba4628b94c1c9a0

curriculum-analyze:
	@test -n "$(COURSES_DIR)" || (echo "Set COURSES_DIR=data/raw/curriculum (one outline file per course)" >&2; exit 2)
	cd backend && $(UV) run --extra role-model --extra curriculum python -m skillgap.market.curriculum \
		--courses "$(abspath $(COURSES_DIR))" --output-root "$(abspath data/processed/curriculum_gap)" \
		$(if $(ROLE),--role "$(ROLE)",) $(if $(COUNTRY),--country "$(COUNTRY)",) \
		$(if $(BATCH_ID),--batch-id "$(BATCH_ID)",) $(if $(PERIOD),--period "$(PERIOD)",) \
		$(if $(TOP_N),--top-n "$(TOP_N)",) $(if $(SEMANTIC),--semantic,)

eligibility-train:
	@test -n "$(SILVER_RUNS)" && test -n "$(OUTPUT_DIR)" || (echo "Set SILVER_RUNS=\"/abs/run ...\" and OUTPUT_DIR" >&2; exit 2)
	cd backend && $(UV) run --extra role-model python -m skillgap.market.eligibility_model train \
		--corpus "$(abspath $(SILVER_CORPUS_DIR))" --gold-dir "$(abspath $(ELIGIBILITY_GOLD_DIR))" \
		--output-dir "$(abspath $(OUTPUT_DIR))" \
		--exclude-sample-dir "$(abspath $(SILVER_TEST_SAMPLE_DIR))" \
		$(foreach dir,$(DEV_SAMPLE_DIRS),--exclude-sample-dir "$(abspath $(dir))") \
		$(foreach dir,$(SILVER_RUNS),--silver-run "$(abspath $(dir))")

eligibility-audit:
	@test -n "$(MODEL)" && test -n "$(OUTPUT)" || (echo "Set MODEL=<model-*.joblib> and OUTPUT=<report.json>" >&2; exit 2)
	cd backend && $(UV) run python -m skillgap.market.eligibility_model audit \
		--model "$(abspath $(MODEL))" --corpus "$(abspath $(SILVER_CORPUS_DIR))" \
		--output "$(abspath $(OUTPUT))" \
		$(foreach dir,$(SILVER_RUNS),--skip-silver-run "$(abspath $(dir))")

.PHONY: tech-filter-label tech-filter-train tech-filter-chat-export tech-filter-chat-import
.PHONY: tech-filter-policy tech-filter-archive
tech-filter-policy:
	@test -n "$(MODEL_DIR)" -a -n "$(SAMPLE)" -a -n "$(LABELS)" || (echo "Set MODEL_DIR, SAMPLE and LABELS" >&2; exit 2)
	$(UV) run --project backend python -m skillgap.market.eligibility_policy \
		--model-dir "$(abspath $(MODEL_DIR))" --sample "$(abspath $(SAMPLE))" \
		--labels-dir "$(abspath $(LABELS))" --output-root "$(abspath data/processed/eligibility_policy)"

tech-filter-archive:
	@test -n "$(MODEL_DIR)" -a -n "$(POLICY)" -a -n "$(PLAN)" || (echo "Set MODEL_DIR, POLICY and PLAN" >&2; exit 2)
	$(UV) run --project backend --extra global-data python -m skillgap.market.eligibility_filter \
		--model-dir "$(abspath $(MODEL_DIR))" --policy "$(abspath $(POLICY))" --plan "$(abspath $(PLAN))" \
		--output-root "$(abspath $(or $(OUTPUT_ROOT),data/processed/eligibility_filter/archive))" \
		--scratch-root "$(abspath $(or $(SCRATCH_ROOT),data/staging/eligibility_filter))" \
		--source-mode "$(or $(SOURCE_MODE),origin)" $(if $(DRIVE_ROOT),--drive-root "$(abspath $(DRIVE_ROOT))",) \
		$(if $(MAX_FILES),--max-files "$(MAX_FILES)",) --batch-size "$(or $(BATCH_SIZE),128)" \
		$(if $(RESUME_RUN),--resume-run "$(abspath $(RESUME_RUN))",)

tech-filter-label:
	@test -n "$(SAMPLE)" || (echo "Set SAMPLE to the mixed raw-source sample folder" >&2; exit 2)
	$(UV) run --project backend python -m skillgap.market.eligibility_training label \
		--sample "$(abspath $(SAMPLE))" $(if $(TOKENS),--token-budget "$(TOKENS)",)

tech-filter-train:
	@test -n "$(SAMPLE)" -a -n "$(LABELS)" || (echo "Set SAMPLE and LABELS" >&2; exit 2)
	$(UV) run --project backend python -m skillgap.market.eligibility_training train \
		--sample "$(abspath $(SAMPLE))" --labels-dir "$(abspath $(LABELS))" \
		--output-root "$(abspath models/artifacts/eligibility_filter)"

tech-filter-chat-export:
	@test -n "$(SAMPLE)" || (echo "Set SAMPLE to the mixed raw-source sample folder" >&2; exit 2)
	$(UV) run --project backend python -m skillgap.market.eligibility_chat export \
		--sample "$(abspath $(SAMPLE))" $(if $(LABELS),--labels-dir "$(abspath $(LABELS))",) \
		--per-batch "$(or $(PER_BATCH),20)" $(if $(LIMIT),--limit "$(LIMIT)",) $(if $(AGAIN),--again,)

tech-filter-chat-import:
	@test -n "$(SAMPLE)" -a -n "$(MODEL_NAME)" || (echo "Set SAMPLE and MODEL_NAME to the chat model you used" >&2; exit 2)
	$(UV) run --project backend python -m skillgap.market.eligibility_chat import \
		--sample "$(abspath $(SAMPLE))" $(if $(LABELS),--labels-dir "$(abspath $(LABELS))",) \
		--model-name "$(MODEL_NAME)"

extractor-data:
	@test -n "$(SILVER_RUNS)" || (echo "Set SILVER_RUNS=\"/abs/run-one /abs/run-two\"" >&2; exit 2)
	cd backend && $(UV) run python -m skillgap.market.extractor_data \
		--corpus "$(abspath $(SILVER_CORPUS_DIR))" \
		--output-root "$(abspath data/processed/extractor_data)" \
		--exclude-sample-dir "$(abspath $(SILVER_TEST_SAMPLE_DIR))" \
		$(foreach dir,$(DEV_SAMPLE_DIRS),--exclude-sample-dir "$(abspath $(dir))") \
		$(foreach dir,$(SILVER_RUNS),--silver-run "$(abspath $(dir))")

extractor-train:
	@test -n "$(DATASET_DIR)" && test -n "$(OUTPUT_DIR)" || (echo "Set DATASET_DIR and OUTPUT_DIR" >&2; exit 2)
	cd backend && $(UV) run --extra extractor-training python -m skillgap.market.extractor_train \
		--dataset-dir "$(abspath $(DATASET_DIR))" --output-dir "$(abspath $(OUTPUT_DIR))" \
		$(if $(EPOCHS),--epochs "$(EPOCHS)",) $(if $(BATCH_SIZE),--batch-size "$(BATCH_SIZE)",) \
		$(if $(CPU),--cpu,)

extractor-bundle:
	@test -n "$(DATASET_DIR)" || (echo "Set DATASET_DIR=data/processed/extractor_data/<id>" >&2; exit 2)
	cd backend && $(UV) run python -m skillgap.market.extractor_bundle \
		--dataset-dir "$(abspath $(DATASET_DIR))" \
		$(if $(DEV_SAMPLE_DIR),--dev-sample-dir "$(abspath $(DEV_SAMPLE_DIR))",) \
		--output-root "$(abspath data/processed/colab_extractor)"

extractor-eval:
	@test -n "$(SAMPLE_DIR)" || (echo "Set SAMPLE_DIR to a gold-labelled sample folder" >&2; exit 2)
	cd backend && $(UV) run --extra extractor-training python -m skillgap.market.extractor_eval \
		--sample-dir "$(abspath $(SAMPLE_DIR))" $(if $(DICTIONARY),--dictionary,) \
		$(foreach spec,$(MODELS),--gliner "$(spec)") \
		--thresholds $(or $(THRESHOLDS),0.5) --labels "$(or $(LABELS),single)" \
		$(if $(PARTIAL),--allow-partial,)

install-role-model:
	cd backend && $(UV) sync --extra role-model --all-groups

role-pilot-score:
	@test -n "$(SAMPLE_DIR)" && test -n "$(OUTPUT)" || (echo "Set SAMPLE_DIR and OUTPUT" >&2; exit 2)
	cd backend && $(UV) run --extra role-model python -m skillgap.market.role_matcher_cli score \
		--sample-dir "$(abspath $(SAMPLE_DIR))" --output "$(abspath $(OUTPUT))"

role-pilot-evaluate:
	@test -n "$(SAMPLE_DIR)" && test -n "$(PREDICTIONS)" && test -n "$(REVIEWS)" || (echo "Set SAMPLE_DIR, PREDICTIONS, and REVIEWS" >&2; exit 2)
	cd backend && $(UV) run python -m skillgap.market.role_matcher_cli evaluate \
		--sample-dir "$(abspath $(SAMPLE_DIR))" --predictions "$(abspath $(PREDICTIONS))" \
		--reviews "$(abspath $(REVIEWS))"

role-corpus-preview:
	@test -n "$(CORPUS_DIR)" && test -n "$(OUTPUT)" || (echo "Set CORPUS_DIR and OUTPUT" >&2; exit 2)
	cd backend && $(UV) run --extra role-model python -m skillgap.market.role_matcher_cli corpus-preview \
		--corpus-dir "$(abspath $(CORPUS_DIR))" --output "$(abspath $(OUTPUT))" \
		--limit "$(or $(LIMIT),256)"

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
	cd backend && $(UV) run uvicorn skillgap.api.main:app --reload --host 127.0.0.1 --port 8000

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

.PHONY: global-fetch global-audit global-freeze global-import global-import-sidecar global-extract global-report global-warm-reports vocab-register cooccurrence-eval roles-assign nearest-eval pathway-model cv-eval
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

global-import-sidecar:
	@test -n "$(CORPUS)" || (echo "Supply CORPUS=/path/to/complete/cloud/corpus" >&2; exit 2)
	$(UV) run --project backend python -m skillgap.market.cli import-sidecar --corpus "$(CORPUS)"

global-extract:
	HF_HUB_OFFLINE=1 TOKENIZERS_PARALLELISM=false $(UV) run --project backend \
		$(if $(filter gliner hybrid,$(or $(METHOD),dictionary)),--extra suggestions,) \
		python -m skillgap.market.cli extract --method $(or $(METHOD),dictionary) \
		$(if $(CORPUS_ID),--corpus-id "$(CORPUS_ID)",) $(if $(LIMIT),--limit "$(LIMIT)",)

global-report:
	$(UV) run --project backend python -m skillgap.market.cli report \
		$(if $(BATCH_ID),--batch-id "$(BATCH_ID)",) \
		$(if $(ROLE),--role "$(ROLE)",) $(if $(COUNTRY),--country "$(COUNTRY)",)

# Compare explanation writers on the most common skills: pass rate and latency per writer.
explain-compare:
	@test -n "$(BATCH_ID)" || (echo "Set BATCH_ID=<completed batch>" >&2; exit 2)
	cd backend && $(UV) run python -m skillgap.market.narrative --batch-id "$(BATCH_ID)" \
		$(foreach writer,$(or $(WRITERS),template),--writer $(writer)) \
		--skills "$(or $(SKILLS),20)" --output "$(abspath data/processed/explanation_writer_comparisons)"

# Store a batch's exact vocabulary so CVs are matched with the same terms and case rules.
vocab-register:
	@test -n "$(TAXONOMY)" || (echo "Set TAXONOMY=/path/to/vocabulary_versions/<id>/taxonomy.json" >&2; exit 2)
	$(UV) run --project backend python -m skillgap.market.cli register-vocabulary \
		--taxonomy "$(abspath $(TAXONOMY))"

# Specific roles from posting titles: rules, then pinned JobBERT-v2 (RULES_ONLY=1 skips it).
roles-assign:
	HF_HOME="$(abspath models/artifacts/huggingface)" TOKENIZERS_PARALLELISM=false \
		$(UV) run --project backend $(if $(RULES_ONLY),,--extra role-model) \
		python -m skillgap.market.cli roles-assign \
		$(if $(CORPUS_ID),--corpus-id "$(CORPUS_ID)",) $(if $(RULES_ONLY),--rules-only,)

# Held-out macro-F1: nearest pathway profile (cosine) against logistic regression.
nearest-eval:
	$(UV) run --project backend python -m skillgap.market.cli nearest-eval \
		$(if $(BATCH_ID),--batch-id "$(BATCH_ID)",)

# Score the CV model on labelled CVs (LABELS=folder with labels.jsonl; see docs/cv-model.md):
# dictionary alone against dictionary plus model. Choose THRESHOLD on development CVs only.
CV_MODEL_DIR ?= models/artifacts/extractor-v1/results/a0c77ccc362c/final
cv-eval:
	@test -n "$(LABELS)" -a -n "$(BATCH_ID)" || (echo "Set LABELS and BATCH_ID" >&2; exit 2)
	cd backend && HF_HUB_OFFLINE=1 TOKENIZERS_PARALLELISM=false $(UV) run --extra suggestions \
		python -m skillgap.market.cv_eval --labels "$(abspath $(LABELS))" --batch-id "$(BATCH_ID)" \
		--model-path "$(abspath $(CV_MODEL_DIR))" --threshold "$(or $(THRESHOLD),0.5)" \
		--output-root "$(abspath data/processed/cv_eval)"

# Train the pathway classifier served on every request (weights and held-out metrics stored per
# batch; serving needs no ML library). REBUILD=1 trains again.
pathway-model:
	$(UV) run --project backend python -m skillgap.market.cli pathway-model \
		$(if $(BATCH_ID),--batch-id "$(BATCH_ID)",) $(if $(REBUILD),--rebuild,)

# Held-out hit@5 of learn-alongside suggestions against "popular minus known", per pathway.
cooccurrence-eval:
	$(UV) run --project backend python -m skillgap.market.cli cooccurrence-eval \
		$(if $(BATCH_ID),--batch-id "$(BATCH_ID)",)

global-warm-reports:
	$(UV) run --project backend python -m skillgap.market.cli warm-reports \
		$(if $(BATCH_ID),--batch-id "$(BATCH_ID)",)

.PHONY: usage-clusters
# Group the sentences naming each pathway's top skills (pinned MiniLM; FETCH=1 downloads it once).
usage-clusters:
	HF_HOME="$(abspath models/artifacts/huggingface)" TOKENIZERS_PARALLELISM=false \
		$(if $(FETCH),,HF_HUB_OFFLINE=1) $(UV) run --project backend --extra role-model \
		python -m skillgap.market.cli usage-clusters $(if $(BATCH_ID),--batch-id "$(BATCH_ID)",) \
		$(if $(TOP_N),--top-n $(TOP_N),) $(if $(PER_SKILL),--per-skill $(PER_SKILL),)

.PHONY: vocab-cycle vocab-audit-report
.PHONY: wikidata-fetch wikidata-link wikidata-load wikidata-sample
WIKIDATA_ROOT := data/processed/wikidata
# Query the public Wikidata service for a taxonomy's skill names (names only, never posting text).
wikidata-fetch:
	@test -n "$(TAXONOMY)" || (echo "Set TAXONOMY to a taxonomy.json" >&2; exit 2)
	$(UV) run --project backend python -m skillgap.taxonomy.cli fetch \
		--taxonomy "$(abspath $(TAXONOMY))" --output-root "$(abspath $(WIKIDATA_ROOT))"

# Link skills and derive broader relations from a saved snapshot (offline, deterministic).
wikidata-link:
	@test -n "$(TAXONOMY)" -a -n "$(SNAPSHOT)" || (echo "Set TAXONOMY and SNAPSHOT" >&2; exit 2)
	$(UV) run --project backend python -m skillgap.taxonomy.cli link \
		--taxonomy "$(abspath $(TAXONOMY))" --snapshot "$(abspath $(SNAPSHOT))" \
		--output-root "$(abspath $(WIKIDATA_ROOT))/links"

# Store a link set in PostgreSQL; the gap report then shows related coverage.
wikidata-load:
	@test -n "$(LINKS)" || (echo "Set LINKS to a link-set folder" >&2; exit 2)
	$(UV) run --project backend python -m skillgap.taxonomy.cli load --links "$(abspath $(LINKS))"

# Write a deterministic review sample of links and every derived edge.
wikidata-sample:
	@test -n "$(LINKS)" || (echo "Set LINKS to a link-set folder" >&2; exit 2)
	$(UV) run --project backend python -m skillgap.taxonomy.cli sample --links "$(abspath $(LINKS))"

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

.PHONY: colab-package
colab-package:
	$(UV) run --project backend python -m skillgap.market.colab_package
