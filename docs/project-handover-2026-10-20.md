# Temporal Skills Engine — project handover

**Snapshot date:** 20 October 2026  
**Repository:** `temporal-analysis-engine`, branch `development`, HEAD `606d75c` at the time of this audit  
**Status:** working local capstone prototype; not a validated labour-market estimator or a production service  
**Audience:** the project owner, supervisor, and the next developer/reviewer

This is a handover of what the repository and locally present artifacts actually show. It separates completed implementation, saved-but-unverified results, development experiments, and future plans. It does **not** imply that local data, database contents, external accounts, or cloud runtimes travel with a Git clone. Consult the linked source documents for command-level detail; where older documents conflict, prefer the dated four-month execution record in [skill scope and O*NET staging](skill-scope-and-onet-staging.md) and the current [README](../README.md).

## 1. Executive summary

Temporal Skills Engine helps a signed-in student, job seeker, or tech enthusiast explore **which explicitly named digital-technical skills appear in a selected set of dated job postings**, how often they appear, and how those posting-level percentages change between adjacent months. The user can search skills, optionally filter to one of six tech career pathways and a recorded country, inspect source-backed evidence, mark skills they know, and see other commonly observed skills worth investigating. The administrator has a separate private workbench for data review and evaluation.

The original proposal emphasized Kenyan university job alerts, skill gaps, and personalized guidance. Time and data constraints led to a deliberate prototype pivot: the **student-facing analysis now uses a global OpenJobData-derived cohort** while the Kenyan MBOX workflow remains a private development/research track. This is a change of data source and present scope, not a claim that Kenyan and global skill demand have been compared. The current product is an **explainable descriptive explorer**, not a CV analyzer, hiring predictor, complete learning-plan generator, or trained career-recommendation model.

The principal completed technical result is a reproducible four-month pipeline over **109,814 deduplicated observed postings dated June–September 2026**, with a versioned **218-term v4 dictionary/alias taxonomy**, complete batch extraction, PostgreSQL evidence, monthly aggregation, a FastAPI read API, and a Clerk-protected React explorer. The largest research gap is **independent accuracy evaluation**: the reserved 200-posting blind skill test set exists but has no saved human reviews as of this audit. Thus there is no defensible final precision, recall, or confidence interval yet.

## 2. Problem statement, objectives, and claim boundaries

### Problem

Students often receive generic advice such as “learn Python” without a dated, inspectable explanation of where a named skill appeared, how many relevant postings mentioned it, whether that share changed, and how the observation depends on role and geography. Static lists also hide data provenance, incomplete periods, and extraction errors. The project addresses this by turning a bounded source corpus into transparent, queryable posting-level skill evidence and carefully qualified trend summaries.

### Current objectives

1. Ingest a pinned source snapshot with descriptions, posting dates, source identity, observation times, and provenance.
2. Identify a bounded set of digital-tech postings, deduplicate posting lifecycles, and keep exclusions auditable.
3. Detect **explicit** named technical-skill spans in descriptions, retain exact text offsets, and normalize aliases to versioned skill IDs.
4. Compute monthly distinct-posting counts, prevalence percentages, and adjacent-period changes with honest denominators and suppression rules.
5. Let authenticated users explore the results, their source evidence, pathway/country filters, and self-declared known skills.
6. Let an administrator review candidate vocabulary and independently label reserved examples so extraction and role eligibility can be evaluated.

### What a chart does and does not say

The counting unit is a **deduplicated observed posting**, not a vacancy, hire, employer, unique position within a multi-role posting, or all worldwide jobs. A skill match means its name or an accepted alias was found in the description; it does **not** prove that the employer required proficiency. A month represents the preserved source posting date, not the email receipt, scraping time, or a guarantee that every listing first appeared in that month. A source-specific trend cannot be generalized to the entire global labour market without coverage/selection analysis. The project has **not established** that Kenyan and global digital-skill demand differ.

The current skill scope includes named languages, frameworks, libraries, developer tools, platforms, databases, cloud services, operating systems, testing/delivery tools, and specific technical methods (for example CI/CD or TDD). Broad pathways/domains (“cybersecurity”, “software engineering”), generic role names, and soft skills are outside the intended mention scope. The v4 baseline still retains some broad legacy terms, notably `Cybersecurity`; this is a known inconsistency to correct in a *new* taxonomy version, not by editing the frozen v4 snapshot. See [scope guideline](skill-scope-and-onet-staging.md).

## 3. Current status at a glance

| Component | Verified state | Important qualification |
| --- | --- | --- |
| Source acquisition | Complete pinned inventory of **438/438** OpenJobData full source files; checksum-backed plan/checkpoints documented | Raw source is private/ignored and not in Git; a live Drive/Colab check was not part of this handover |
| Frozen analysis corpus | Local manifest and `postings.jsonl` present; **109,814** records, June–September 2026, `source_complete: true` | Source-specific, title-rule-selected cohort, not a census |
| Database | PostgreSQL schema, migrations, importer, versioned extraction/evidence tables implemented; prior import/reconciliation documented | This audit could not query the live Docker database (socket permission denied); persisted DB state is reported from saved records, not freshly revalidated |
| Eligibility | Automated explicit-title role-family rules plus manual-review tooling and a JobBERT-v2 pilot | False admissions/misses are known; no accepted full-corpus semantic role classifier |
| Skill vocabulary | Pinned O*NET 31.0 Software Skills staging; 801 literal candidate names discovered outside the test set; admin decisions promoted to **218-term v4** | “218 tracked terms” is vocabulary size, **not measured coverage** |
| Skill extraction | v4 dictionary/alias batch completed for all **109,814** postings | No fine-tuning; semantic GLiNER is a small development smoke test, not the published batch |
| Trends/evidence | Monthly report, pathway and country filters, percentages, period changes, source snippets/offsets | Results remain provisional pending role and extraction accuracy evaluation |
| Student frontend | Clerk-protected Explore, Skill landscape, Trends, My skills pages; skill bubbles/search/known-skill flow | “Explore next” is a rule-based evidence ranking, not career-fit inference |
| Admin frontend | Email boundary/skill review, extraction, eligibility, vocabulary, blind test review | Review endpoints require admin ID and development flag; artifacts must be mounted/present |
| Evaluation | Synthetic tests and mechanical integrity checks; 48-posting development samples; disjoint **200-posting** skill test sample | Test sample has no `human-reviews.jsonl`; no final precision/recall yet |
| Deployment | Local Compose and private Tailscale Serve instructions | No verified public production deployment, operational monitoring, or account-deletion integration |

## 4. Architecture and end-to-end data flow

```text
OpenJobData pinned full files (438) on personal Drive
  -> checksum-verified, restartable Colab acquisition/processing
  -> lifecycle consolidation, description/date/title screening, exact deduplication
  -> immutable four-month corpus + manifest + extraction sidecar
  -> PostgreSQL market_corpora / market_postings
  -> versioned dictionary/alias extraction batch
  -> market_posting_extractions + market_skill_evidence
  -> monthly report/cache in PostgreSQL
  -> authenticated FastAPI market endpoints
  -> React student explorer (filters, charts, evidence, known-skill preferences)

Private Kenyan MBOX -> email candidate splitter -> human boundary review
                    -> canonical role/skill labels -> private extraction/evaluation workbench

O*NET 31.0 workbook -> candidate staging -> literal corpus discovery
                    -> name-only Groq triage suggestions -> admin decisions
                    -> immutable taxonomy version -> full-corpus rerun
```

The architecture is a **modular monolith**. HTTP logic is in `backend/src/skillgap/api`, market orchestration/statistics in `market`, private email annotation in `annotation`/`ingestion`/`preprocessing`, and persistence in SQLAlchemy repositories/models. PostgreSQL is the source of truth; no Neo4j/knowledge-graph service or microservice system has been introduced. Any future graph view should initially be derived from relational posting–skill–period edges, not presented as existing infrastructure. Docker Compose manages local processes; it does not turn them into independently deployed microservices.

### Data provenance and temporal semantics

The source revision is `c364cb2b42f835da744e5bd4da32a9d66f06d605` of [`scholarweave/Jobs-Dataset-v2`](https://huggingface.co/datasets/scholarweave/Jobs-Dataset-v2). Full records were chosen because minimal variants often lack usable descriptions. Processing preserves source file and checksum, source row/text hashes, schema/event information, posting/lifecycle identity, selected description field, source posting date, observation time, and geography quality. Updates of one lifecycle are not counted as new jobs; explicit reopenings can be separate; older legacy reopenings remain unresolved and are counted once. Exact same-company text deduplication can still merge genuinely distinct vacancies. Earliest usable observed text may differ from the original text.

The frozen corpus ID is `1609fe83ad48a23bd13938cc096b7af6b919b4ceef21873d0643fdfe14cd7a15`. Its manifest lists **32,068** June, **28,253** July, **24,055** August, and **25,438** September postings. Role-family counts are software engineering 40,264; data/AI 26,421; infrastructure 20,673; QA 13,410; cybersecurity 7,341; mobile development 1,705. These are *automated title-rule classifications*, not human-verified occupational totals. The country field uses conservative supplier-to-ISO/name normalization; missing or ambiguous geography is not silently assigned. A 12-month corpus is **not** currently frozen or processed.

The four-month corpus manifest is at the ignored local path `data/processed/global_corpora/<corpus-id>/manifest.json`; it records `source_complete: true`, all 438 planned/completed files, hashes, source revision, scope, counting unit, exclusions, and limitations. Do not edit the manifest or `postings.jsonl` in place. A new time window or eligibility policy must produce a **new corpus ID**.

## 5. Skill discovery, extraction, normalization, and model reality

### Frozen baseline and O*NET augmentation

The project-specific v3 taxonomy had 164 tracked terms. The pinned **O*NET 31.0 Software Skills** workbook was staged as *candidate vocabulary*, not imported wholesale; occupation `Title` and `O*NET-SOC Code` are provenance rather than skill names, and O*NET “Hot Technology”/“In Demand” flags are not this corpus's monthly percentages. Literal candidate discovery scanned **109,614** non-test postings and found **801** candidate names with at least one match. A bounded Groq pass sent **only term names and opaque IDs**, not descriptions or private email/CV content. It produced suggestions, which were reviewed through the admin vocabulary page; known misleading or ambiguous terms were quarantined or excluded from bulk approval. Model-assisted bulk decisions are provisional vocabulary curation, **not independent human gold labels**.

Approved decisions were promoted to immutable `local-skills/v4-onet31-899dcd368e37` (218 terms: 54 additions and four aliases over v3). The locally present snapshot is `data/processed/vocabulary_versions/6a1c8b7ee55ff4b4d1dba3c42c00b40c12a1ebfff468d6ea2141a89fa92ba870/taxonomy.json`. Its version and **218 `terms`** were checked during this handover. The saved v4 market batch ID is `37c18c779f07364720b38781fb4700f8692ab90e0e9d68561bd61aa436dde29c`; the execution record reports complete processing in each of the four months and 11,559 postings with no tracked match (still in denominators). A v3 run had 11,769 zero-match postings. That decrease is *not* an accuracy or recall estimate.

The production analysis path today is **literal dictionary/alias matching** with exact source spans and normalization to one canonical skill ID. It does not infer a skill merely from job title, role, related term, or semantic similarity. A bare AWS mention, for example, must not become AWS Lambda/S3. This is an intentional precision/reproducibility choice, but it misses aliases and long-tail or emerging tools. Known examples include TeamCity, Bitbucket, Spock, and unprefixed Groovy. Some QA/application title rules also admit non-software postings. Improve them through a new version and **rerun all months**, otherwise apparent trends can be artifacts of taxonomy drift.

There is **no trained project-specific semantic skill model** behind the published global numbers. Optional pretrained `urchade/gliner_small-v2.1` extraction/hybrid code exists, and a one-posting local smoke test generated candidate spans; it has not been accepted or accuracy-tested for the full corpus. JobBERT-v2 is a separate English **job-title similarity** pilot, not a description skill extractor; its accept/reject/review proposals were not used to recalculate this corpus. A future GLiNER fine-tune, contextual validation model, or LLM mention classifier remains an experiment that needs labels, a held-out evaluation, resource planning, and explicit comparison against the dictionary baseline. Do not describe the current system as “trained AI skill extraction.”

### Why not automatically approve every name?

A name-only model can say that a term *looks like* a technology but cannot establish that a particular posting uses it as a skill requirement. In the pilot it confidently misclassified compliance/recruiting terms. Conversely, a dictionary cannot detect unseen names or distinguish every ambiguous use. The defensible architecture is a pinned vocabulary plus exact evidence, a candidate-discovery/review loop, and independent posting-level evaluation; optional semantic extraction can be introduced if it demonstrably improves the error profile.

## 6. Statistics and explainability contract

For a skill, month, pathway, and optional country filter:

`posting frequency = number of distinct eligible postings with >=1 mapped mention`

`posting share (%) = 100 × posting frequency / all eligible postings in that month and filter`

Repeated mentions in one posting raise occurrence count but **not** prevalence. A posting with zero tracked skills remains in the denominator once successfully processed. A failed/unprocessed posting is not treated as a zero-skill posting. The API withholds percentages until extraction covers the complete filtered month; an empty month is not “0% demand.” Adjacent-month change is in **percentage points** (and relative change is separate), with comparisons suppressed when either month is incomplete or has fewer than 30 eligible postings. Thirty is a conservative display floor, not proof of statistical significance. The `market_trend_cache` stores completed report/filter results for responsiveness.

The user-facing explanation should always show the source, source revision/window, denominator, extraction method/taxonomy version, role/country filter, and exact source phrase with a link where available. It should say “posting mentions” or “observed in these postings,” not “jobs require,” “people hired,” or “globally demanded.” The “explore next” list subtracts self-declared known skills from observed popular skills; it is a transparent ranking, not a validated recommendation engine.

## 7. User journeys, authentication, and access

**Student:** Clerk sign-in/sign-up (configured email/password, Google, Apple, GitHub) → open exploration without a required pathway → search/view the skill landscape bubble visualization → inspect monthly trends and evidence → optionally choose one of six tech pathways/country filters → add/remove known skills → view unexplored commonly observed skills. The four user routes are `/`, `/landscape`, `/trends`, and `/my-skills`. A “new session” action warns before clearing prior pathway/known-skill answers. Account preferences store a Clerk user ID, optional pathway, known skill IDs, and update time in PostgreSQL; credentials remain with Clerk. A usable prepared/empty state appears when no corpus is loaded.

**Administrator:** a separately allowlisted Clerk **user ID** (not email/name) opens `/admin`. The workbench contains development/training email boundaries, development/training skill labels, private extraction, global role eligibility, vocabulary curation, and blind global skill-test review. The frontend hiding admin navigation is not the security boundary: FastAPI verifies Clerk session tokens and checks the allowlist for admin routes. Private annotation/test endpoints additionally require development mode and `ANNOTATION_REVIEW_ENABLED=true`; extraction has its own opt-in flag. Do not enable these routes on a public production service.

**Remote private review:** [private Tailscale Serve instructions](private-remote-review.md) describe a separate loopback Vite/backend pair and Clerk authorization for one exact private HTTPS origin. It is *not* a public deployment. Keep the host awake, both devices in the same restricted tailnet, and Funnel off. Review snapshots can contain real job descriptions and should not be opened on untrusted devices.

## 8. Codebase map

| Path | Responsibility |
| --- | --- |
| `backend/src/skillgap/market/cloud.py`, `cloud_corpus.py`, `openjob.py` | Full-source acquisition/checkpoints, lifecycle consolidation, payload/date/title screening, frozen corpus |
| `backend/src/skillgap/market/corpus.py`, `service.py`, `sidecar.py` | Canonical posting contract, immutable import, versioned/resumable extraction, cloud sidecar reconciliation |
| `backend/src/skillgap/market/statistics.py` | Posting-level prevalence, completeness rules, period comparisons, evidence and cached reports |
| `backend/src/skillgap/market/onet_vocab.py`, `candidate_discovery.py`, `candidate_llm.py`, `candidate_review.py`, `candidate_promotion.py` | External vocabulary staging, candidate ranking, Groq suggestions, admin decisions and immutable promotion |
| `backend/src/skillgap/market/role_matcher.py`, `eligibility_review.py`, `skill_test_review.py`, `cloud_eval.py` | JobBERT pilot, blind review storage, held-out test review/evaluation tooling |
| `backend/src/skillgap/annotation`, `ingestion/email`, `preprocessing` | Private Kenyan MBOX parsing, role splitting, manual labels, skill suggestions, dataset audit |
| `backend/src/skillgap/extraction` | Dictionary/GLiNER/hybrid extraction shared with private workflows |
| `backend/src/skillgap/database/models.py`, `migrations/versions` | PostgreSQL schema and Alembic migrations (through `0008_market_trend_cache`) |
| `backend/src/skillgap/api/routes`, `api/auth.py` | FastAPI routes, Clerk token checks, admin/development gates |
| `frontend/src/CareerApp.tsx`, `SkillUniverse.tsx`, `SkillPicker.tsx` | Signed-in student flow, trends/evidence, interactive skill landscape and known skills |
| `frontend/src/DashboardLayout.tsx`, review/workspace components | Private dark admin sidebar and review pages |
| `Makefile`, `compose.yaml`, `compose.production.yaml`, `.github/workflows` | Developer commands, local/production-container definitions, CI |
| `data/processed`, `data/annotations`, `models/artifacts` | **Ignored local artifacts**; not portable via Git |

Principal database entities are `market_corpora`, `market_postings`, `market_extraction_batches`, `market_posting_extractions`, `market_skill_evidence`, `market_trend_cache`, and append-only `market_candidate_decisions`. `skills` is version-keyed. `user_preferences` holds only user focus/known-skill IDs. The private Kenyan track uses `source_records`, `vacancies`, `extraction_runs`, and `extracted_skill_mentions`. See [database models](../backend/src/skillgap/database/models.py) and migrations for the exact constraints, foreign keys, and indexes.

The signed-in market API exposes corpora, facets, batches, trend reports, and skill evidence under `/api/v1/market`. `/api/v1/account` handles session and preferences. Admin review APIs are separate. The `/health` endpoint is a liveness check, not proof that PostgreSQL, corpus, Clerk, or review artifacts are healthy. API docs are served locally at `/docs`.

## 9. Reproduction and local operation

### Prerequisites and configuration

Use Python 3.12 with `uv`, Node 22.12+ or 24+ and pnpm 11.19, Docker Compose/PostgreSQL 16, and a Clerk development application. Clone the **`development` branch**; `main` is an older environment-bootstrap branch. Copy `.env.example` to ignored `.env` and set matching Clerk publishable/secret keys, local database credentials, exact authorized browser origins, and your admin Clerk user ID if reviewing. The social providers must be enabled and tested in Clerk. Never commit or paste `.env`, keys, raw MBOX/CV data, source exports, private labels, or generated model artifacts. Follow [README setup](../README.md) and [auth guide](authentication-and-user-flow.md).

Minimal local startup from the repository root:

```sh
make bootstrap
docker compose up -d db
make migrate
make dev-backend       # separate terminal
make dev-frontend      # separate terminal
```

Alternatively run `docker compose up --build -d`, then `docker compose exec backend uv run alembic upgrade head`. The standard Compose backend explicitly leaves private annotation review disabled. `make dev-review-backend` opts into local review; do not run it as a public service. Default app/API ports are 5173/8000. `make help` lists all commands.

### Recreating the *current* four-month result

A Git clone alone cannot recreate it. The 438 source files, frozen corpus, v4 taxonomy snapshot, extraction outputs, PostgreSQL contents, private decisions, and review samples are ignored. Acquire the exact artifacts from the project owner/authorized Drive, verify checksums/source revision and `source_complete: true`, then apply migrations. With a valid frozen corpus folder and v4 taxonomy file, run (with appropriate local absolute paths):

```sh
make global-import CORPUS=/absolute/path/to/frozen-corpus
SKILL_TAXONOMY_FILE=/absolute/path/to/v4-taxonomy.json \
  make global-extract METHOD=dictionary CORPUS_ID=1609fe83ad48a23bd13938cc096b7af6b919b4ceef21873d0643fdfe14cd7a15
make global-report BATCH_ID=37c18c779f07364720b38781fb4700f8692ab90e0e9d68561bd61aa436dde29c
make global-warm-reports BATCH_ID=37c18c779f07364720b38781fb4700f8692ab90e0e9d68561bd61aa436dde29c
```

The batch ID above matches the existing snapshot/config; **a changed code version, taxonomy file, or corpus generates a different valid batch ID**. Use the ID returned by the new extraction run rather than forcing the old one. Verify all four month processed counts equal eligible counts, then inspect source-backed evidence and report metadata. `make global-fetch` / `global-freeze` refer to an earlier Kaggle/Hacker News prototype and are **not** the way to independently rebuild this OpenJobData cohort. For that, follow [Colab setup](colab-setup.md), [OpenJobData workflow](openjobdata-workflow.md), and [frozen corpus audit](global-corpus-audit.md). The earlier `docs/global-workflow.md` describes historical prototype steps; do not mistake its 2,141-posting Kaggle cohort for the current 109,814-posting result.

### Private test review

The local frozen test folder is `data/processed/skill_test_samples/evaluations/5e1003fe71add33dafb0411172828e76fd9816dcbafdd71c372f854b8d66ecdd/`. It has `manifest.json`, `sample.jsonl`, a 200-line `review-template.jsonl`, and an **exported v4 predictions file**; there was no `human-reviews.jsonl` at this handover. The review UI deliberately hides predictions. Keep that separation intact. Do not reveal prediction counts or suggest spans to the independent reviewer before blind labeling. See [blind review procedure](private-remote-review.md#blind-skill-extraction-test-review) and [evaluation gate](skill-scope-and-onet-staging.md#evaluation-and-promotion-gates).

## 10. Verification evidence and limitations of this audit

Saved project records document four-month import, complete v4 extraction, monthly reports, evidence-offset validation, and source/corpus hashes. The current local disk contained the frozen corpus manifest, v4 snapshot, reports, and test sample. The 48-row eligibility development sample had **48 saved review rows**. Its score against the model/baseline was **not recomputed** in this handover. There was **no saved independent 200-posting skill gold-label file**. The earlier 48-posting extraction sample is a *development/error-analysis* set, not an untouched final test.

I ran backend unit tests directly from the existing virtual environment: **147 passed, 2 deprecation warnings**. Backend Ruff also passed. Backend mypy **did not pass**: eight errors across five files, including missing local type annotations, SQLAlchemy `FromClause.insert` typing, a candidate-decision literal mismatch, and missing optional `sentence_transformers` imports. The standard `make test-backend` wrapper could not initialize `uv`'s cache under this restricted environment, so this is a unit-test result rather than a full CI-equivalent run. The shell's default Node is **22.11.0**, below the project's declared minimum; with the available Node **24.19.0** runtime, the proper pnpm frontend commands passed: **46 tests in 11 files**, lint, typecheck, and production build. An earlier direct Vitest invocation from the repository root produced `ERR_REQUIRE_ESM`; the supported pnpm command from the frontend directory did not. The build warned that its main JS chunk is over 500 kB, a performance follow-up rather than a build failure. PostgreSQL integration tests, end-to-end Clerk/browser flow, Docker service state, and production startup were **not verified in this handover**. `docker compose ps` was denied access to the local Docker socket, so do not infer that the currently running database matches the documented report.

## 11. Outstanding work, prioritized with acceptance criteria

### P0 — accuracy and capstone evidence (do before stronger claims)

1. **Finish blind skill-test labels.** Independently review all 200 held-out postings, including the 30 intentionally selected dictionary-zero cases, marking whether each is a digital-tech role and every explicit, smallest-span technical term in its description. Keep unrecognized terms unmapped rather than guessing an ID. Confirm source hashes and preserve the blind workflow. **Done when:** 200/200 valid `human-reviews.jsonl` rows exist and the review API/evaluator accepts them. If workload is infeasible, agree a smaller predeclared primary sample with the supervisor; do not silently stop early and call the result a 200-posting evaluation.
2. **Evaluate v4 on the untouched test set.** Use the already exported v4 predictions only after blind labels are complete. Report exact-span and normalized-ID precision/recall, false positives/negatives, pathway breakdown, zero-prediction behavior, and posting-cluster uncertainty intervals. **Done when:** the evaluation command produces a saved, version-bound result and the write-up states limitations; no tuning on this same test set before reporting it.
3. **Resolve eligibility/scope errors.** The title rules admit non-software QA, coating/materials “application development,” and some power-control roles; they miss some digital-tooling roles. Review accepted/rejected records (the 48-row development review is available), set an explicit boundary for embedded, hardware, MarTech, clinical data, and similar cases, then reserve a fresh disjoint eligibility test before claiming role precision/recall. **Done when:** a frozen new eligibility policy and an independent error report exist. Do not overwrite the original corpus or silently change denominators.
4. **Fix vocabulary and rerun consistently.** Use development errors plus the held-out result *after it has been measured* to plan v5; remove/narrow broad terms like `Cybersecurity`, add missed names/aliases, and audit ambiguous matches. **Done when:** an immutable v5 taxonomy and complete four-month v5 batch/report exist, with v4 preserved for comparison. If v5 is tuned on the 200-posting test set, reserve a new untouched final test before calling its metrics unbiased.
5. **Restore a fully green quality gate.** Fix the eight current backend mypy errors and verify optional JobBERT dependency typing/CI policy. The current shell defaults to Node 22.11.0, while the frontend requires 22.12+ or 24+; Node 24.19.0 passed frontend tests, lint, typecheck, and build locally. Update the active Node version or shell manager, rerun `make test-frontend` and the other checks from a normal fresh shell, and confirm GitHub CI agrees. The >500 kB main JS chunk can be split later if load performance warrants it. **Done when:** a fresh-clone/CI run passes backend tests/Ruff/mypy and frontend tests/lint/typecheck/build without relying on undocumented runtime paths.

### P1 — demonstrate a trustworthy complete product workflow

6. **Revalidate the running integration.** Start a fresh isolated PostgreSQL instance, apply Alembic through `0008`, import the matching corpus/taxonomy, verify batch completeness and report totals, sign in through Clerk, change known skills, open all four student routes, inspect trend/evidence links, and test admin/non-admin authorization and disabled review routes. Record expected vs actual results and corrections. **Done when:** a dated demonstration script and test log reproduce input → processing → stored evidence → API → usable UI.
7. **Add evaluation-facing UI/wording safeguards.** Keep “tracked skills” rather than “all observed skills”; show source/window, selection caveats, total/processed counts, unknown geography, comparison suppression, taxonomy/batch version, and zero-match share close to visualizations. Check keyboard/mobile accessibility and comprehension with real students. **Done when:** usability findings and changes are documented, not just screenshot-polished.
8. **Document the changed research design.** Update proposal Chapters 4–5, diagrams, objectives, sampling/data provenance, operational definitions, evaluation protocol/results, system test table, and explicit pivot from Kenya-first to global prototype. Reconcile outdated older docs. **Done when:** a supervisor can trace each objective to code, a demo screen, and evidence, and no chapter claims a trained model or Kenyan/global comparison that was not performed.
9. **Test security and operations before public access.** Add production Clerk keys/origins and verify enabled providers, account deletion/synchronization for `user_preferences`, least-privilege/admin behavior, review-route isolation, secret handling, database backups/restore, HTTPS, rate limiting/abuse controls where needed, logging/monitoring, and deployment smoke tests. The checked-in production Compose file is only a starting configuration, **not a production-readiness sign-off**. **Done when:** a deployment checklist and rollback/restore drill pass.

### P2 — valuable extensions, contingent on time/evidence

10. **Expand beyond four months only after auditing supportable coverage.** The 438 files are source *parts/snapshots/events*, not 438 months or a guaranteed year of comparable postings. Audit usable distinct posting dates, monthly counts, file/snapshot coverage, text quality, and lifecycle duplication for candidate months. Exclude incomplete months; freeze a new complete-source, versioned window. **Done when:** each included month has a defensible denominator and all months use the same eligibility/taxonomy/extraction versions. Sparse old posting dates within newer snapshots must not be presented as an independently captured historical time series.
11. **Compare semantic extraction or train a model if it earns its cost.** Pilot GLiNER on the labeled development set, measure incremental recovered true mentions and false positives against the dictionary, and only then decide whether full-corpus semantic inference or fine-tuning is justified. JobBERT may assist role eligibility after its own independent test. **Done when:** method/version-specific test metrics, runtime/cost, and error examples show material improvement; never mix model outputs into the frozen dictionary batch.
12. **Extend Kenyan work as a separate source.** Continue email boundary/skill review, test zero/one/many jobs per digest, record email vs source posting date, respect sender consent/privacy, and independently validate any future scraper. Do not merge Kenyan alert percentages with the OpenJobData time series without a comparable sampling/coverage design. **Done when:** a separate source-specific cohort and evaluation can be shown; a Kenya/global difference remains a hypothesis until tested.
13. **Add personalization carefully.** CV parsing, a skills-to-career feature, learning plans, and advanced semantic recommendations are not complete. For any one, define consent/deletion, input data, baseline, explanation, evaluation, and time budget before implementation. The current known-skill subtraction is a useful MVP but should not be oversold.

## 12. Immediate next handoff sequence

1. Confirm the owner and supervisor accept the **global, source-specific descriptive** project framing and the remaining evaluation scope.
2. Resolve backend mypy failures, select a supported Node runtime in the normal shell, and verify both quality gates in CI; separately verify PostgreSQL/Clerk integration on a fresh setup.
3. Preserve the untouched 200-posting review state; carry out blind labels and export a private backup.
4. Evaluate v4 *once* against that held-out gold set; record precision/recall and errors honestly.
5. Version, rerun, and compare any eligibility/taxonomy/model changes; do not mutate frozen data.
6. Update research chapters and demonstration script from the measured results.
7. Treat year expansion and public deployment as distinct follow-on decisions, not prerequisites for a defensible four-month capstone prototype.

## 13. Ownership, privacy, and reproducibility notes

- The repository intentionally excludes raw OpenJobData Parquet, MBOX, emails, CVs, private labels/reviews, database dumps, generated reports, model weights, and `.env`. An authorized handover must transfer these through a private channel and **verify checksums**; Git history alone is insufficient.
- Personal Drive and Colab are data-processing/storage resources, not production infrastructure. The notebook runtime can disconnect; acquisition relies on verified checkpoints and manifests. Never start multiple writers against the same run folder.
- Source-data licensing/redistribution terms and provider attribution should be checked before publishing raw descriptions or public downloads; the app's source links/excerpts do not themselves settle redistribution rights.
- All public trend reports should retain their corpus ID, source revision, taxonomy version, extraction batch ID, code hashes, and calculation definitions. Preserve historical v3/v4 results even after a v5 rerun.
- No API key should be placed in `.env.example`, frontend source, screenshots, or this document. If a credential was ever disclosed or committed, rotate it rather than relying on deletion from the working tree.
- Local review samples and the final gold set must be kept out of routine candidate discovery and prompt/threshold tuning. The 48-posting extraction set is development data; the 200-posting set is the reserved independent test.

## 14. Canonical references

- [README](../README.md) — current prototype statement and setup.
- [Product boundaries](../PRODUCT.md) and [design system](../DESIGN.md) — current user/admin product intent.
- [Frozen global corpus audit](global-corpus-audit.md) — four-month counts, known selection errors, sample identities.
- [Skill scope, O*NET staging, v4 execution and evaluation plan](skill-scope-and-onet-staging.md) — vocabulary and test details.
- [OpenJobData schema and source workflow](openjobdata-workflow.md), [Colab setup](colab-setup.md), [architecture decision](architecture/0001-colab-drive-batch-processing.md) — source processing and reproducibility.
- [Authentication and user flow](authentication-and-user-flow.md), [private remote review](private-remote-review.md) — access boundaries and blind test UI.
- [JobBERT title pilot](jobbert-title-pilot.md), [Kenyan training review](training-review.md) — experimental and private side tracks.
- [Backend models](../backend/src/skillgap/database/models.py), [market statistics](../backend/src/skillgap/market/statistics.py), [student UI](../frontend/src/CareerApp.tsx), [Makefile](../Makefile) — implementation entry points.
