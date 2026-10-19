# Temporal Skills Engine

A final-year Computer Science capstone for analysing technical-skill mentions
in international job postings over time and generating evidence-based learning
priorities. The initial global prototype uses a versioned historical hiring-post
cohort; its data cutoff is displayed explicitly. The Kenyan email pipeline remains
available for later local-market research.

## Global market workflow

The public corpus audit, freeze, PostgreSQL import, resumable batch extraction,
and read-only trend/evidence API are documented in [the global workflow guide](docs/global-workflow.md).
The schema-aware OpenJobData adapter and broader paired coverage audit are
documented in [the OpenJobData workflow guide](docs/openjobdata-workflow.md).
After importing a completed extraction batch, run `make migrate` and
`make global-warm-reports BATCH_ID=<completed-batch-id>` to cache the all-pathway
and six pathway trend reports in PostgreSQL. Country-specific combinations are
cached after their first request. The cache is keyed by batch and filters, so a
new extraction version needs its own warm-up.
For full acquisition using personal Google Drive and Colab, run `make colab-package`
and follow [the Colab setup guide](docs/colab-setup.md).
The bounded English-title JobBERT-v2 experiment and its evaluation gate are in
[the title pilot guide](docs/jobbert-title-pilot.md); it does not change the
frozen corpus or replace description-based skill extraction.
The [technical-skill scope and O*NET staging guide](docs/skill-scope-and-onet-staging.md)
explains the pinned 31.0 candidate vocabulary, why occupation titles are retained
only as provenance, and the separate held-out evaluation gate.
Start with `make global-fetch`, `make global-audit`, and `make global-freeze`.

## Architecture

The project is a modular monolith:

- **Frontend:** React, TypeScript and Vite
- **Backend:** FastAPI and Python 3.12
- **Database:** PostgreSQL
- **Development orchestration:** Docker Compose
- **Dependency managers:** `uv` for Python and `pnpm` for TypeScript

The intended data path is:

```text
job sources -> ingestion -> preprocessing -> skill extraction
            -> taxonomy mapping -> temporal analysis
            -> recommendations -> API -> frontend
```

## First-time setup

```bash
cp .env.example .env
make bootstrap
make up
```

Then open:

- Frontend: http://localhost:5173
- API documentation: http://localhost:8000/docs
- API health check: http://localhost:8000/health

## Common commands

```bash
make help
make dev-backend
make dev-frontend
make test
make lint
make compose-check
```

## MBOX ingestion

The ingestion command reads Gmail Takeout archives without modifying them. It
creates privacy-reduced JSON Lines staging records and a provenance manifest
containing source/output checksums, parser version, parameters and record
counts. Both outputs remain local under the ignored `data/staging/` zone.

Inspect aggregate headers without reading complete bodies or displaying email
subjects:

```bash
make inspect-mbox MBOX="/absolute/path/to/job-alerts.mbox"
```

Begin with a small extraction and review its warnings and staging records:

```bash
make extract-mbox MBOX="/absolute/path/to/job-alerts.mbox" LIMIT=20
```

When the sample is satisfactory, omit `LIMIT` to process the complete archive.
The staging schema represents one email alert per record.

Transform valid alerts into vacancy candidates:

```bash
make split-vacancies
```

This produces three ignored local datasets:

- `data/processed/vacancy_candidates.jsonl` contains vacancy-level candidate
  records with source provenance, deterministic keys and split confidence.
- `data/staging/quarantined_email_alerts.jsonl` contains source references and
  recovery actions for truncated, unreadable or invalid records. Quarantined
  records do not enter vacancy statistics.
- `data/processed/vacancy_review_issues.jsonl` identifies ambiguous candidates
  requiring review before canonical publication.

The splitter uses explicit numbered or labelled job headings first. In digests
without those headings, it can also propose a boundary when a star-marked
company heading is followed by a plausible star-marked role title. Such
boundaries remain review-required because bold formatting alone is not proof
of a vacancy. Alerts without a supported boundary receive one low-confidence
fallback and a review issue.

## Human review and evaluation

After generating candidates, create the seeded 60-alert review sample:

```bash
make annotation-sample
make annotation-audit MBOX="../Capstone Job Alerts.mbox"
make annotation-review-fallback
make annotation-evaluate
```

For a visual review workflow, start the private local servers in two terminals:

```bash
make dev-review-backend
make dev-frontend
```

Open `http://127.0.0.1:5173`, choose **Development data → Email boundaries**, and
review the fallback queue. The page shows line-numbered staged email text,
supports clicking lines to set each vacancy span, saves one label at a time,
and lets you revise saved labels. It uses the same ignored JSONL files as the
terminal workflow, so `make annotation-evaluate` works afterward. If the
Docker development stack is already using ports 8000 or 5173, stop it first
with `make down`. This annotation API is disabled by default, enabled only by
`make dev-review-backend`, and unavailable when `ENVIRONMENT=production`.
The frontend tooling needs Node.js 22.12+ or 24+; Node 22.11 cannot run the
current test stack.
Use it only on your own machine; do not publish this review server or private
alert data.

Run `make annotation-review` repeatedly to label one alert at a time. The
`annotation-review-fallback` target instead prioritises alerts for which the
splitter emitted a whole-email fallback. `annotation-audit` writes private,
aggregate counts of structural cues; omit `MBOX` for staged-text-only counts.
These counts are clues for refining rules, not inferred vacancy counts. The
reviewer sees source lines, then records the true role count, boundaries,
titles, tech relevance, market scope and any explicit posting date. Labels are
saved after each completed alert. `make annotation-evaluate` reports progress
and splitter metrics, with undefined rates shown as `null` until sufficient
labels exist. All sample, label and report files stay under ignored
`data/annotations/`. The detailed rubric is in `data/annotations/README.md`.
Market-scope evidence is stored separately from the scope choice: a
university-curated Kenyan opportunity is not automatically a verified Kenya
work location. Existing labels can be reviewed and backed up with
`./scripts/annotate.sh backfill-scope-basis --apply`.

## Frozen split and canonical vacancy dataset

After the development review sample exists, freeze a separate untouched
holdout **once**, before further rule or model tuning:

```bash
make freeze-split
make build-dataset
```

`freeze-split` writes an ignored `data/annotations/frozen_alert_split.jsonl`
and checksum manifest. Existing sampled alerts (including exact duplicates)
remain development examples. It reserves 40 other usable alerts as a holdout
using a fixed seed and year/current-layout strata; the remaining alerts are a
train pool. It refuses to overwrite the split. Exact repeated email or
candidate text stays in one partition; near-duplicate reposts still need an
audit. The dashboard keeps development and training queues in separate sidebar
groups. Holdout data is not exposed in either group; do not use or tune on
holdout labels yet.

`build-dataset` can be rerun as development labels grow. It writes ignored
`data/processed/canonical_vacancies.jsonl` and an aggregate quality report.
Each canonical row comes from a completed human-labelled role span, with
source line numbers, source and text hashes, an email observation time,
posting-date evidence, Kenyan-scope evidence, review status and partition.
Unreviewed splitter candidates, non-job alerts and ambiguous/deferred labels
are excluded. Holdout labels are rejected. The report makes this dataset's
coverage and limitations visible; it does **not** certify the data for skill
model training. Skill-span annotation and a held-out evaluation workflow are
still required.

## Skill-span annotation

When revising already annotated email labels, run `make dataset-refresh-audit`
before replacing canonical data. It rebuilds into a separate private snapshot
and flags changed eligibility, source text and stale skill labels/proposals;
the working dataset and all human labels are left untouched. Resolve blockers
before running a normal dataset build.

Training email review now offers **Prefill proposed boundaries**: rule-based
titles/ranges are editable drafts and require explicit confirmation before save.
Relevance, location evidence and posting dates remain human decisions.
`make boundary-evaluate` compares revised and original splitting separately,
without overwriting the inputs bound into the frozen split. Development email
review remains independent. See [the review guide](docs/training-review.md).

Run `make build-dataset` after role review, then start the private local review
servers with `make dev-review-backend` and `make dev-frontend`. Choose
**Development data → Technical skills** in the sidebar. The queue contains only
human-verified, tech-relevant, non-duplicate canonical vacancies; the frozen
holdout is excluded. Select the exact skill phrase in the source text, add it,
then choose a provisional local skill ID or **Unmapped**. Record whether the
advert states it as required, preferred, merely mentioned, or unclear. You can
add multiple mentions to one vacancy: highlight the next phrase and choose
**Add mention** again. The mapping dropdown applies only to its own mention.
If highlighting is unreliable, enter the source spelling in **Find exact
skill phrase**, choose an occurrence when repeated, and use **Add exact
phrase**. This preserves exact source offsets, including Unicode characters.
Add every explicit skill before saving the vacancy. You can
also explicitly mark a role as having no extractable skill mentions or defer
it. Saved labels can be revised.

Labels are stored locally in ignored `data/annotations/skill_labels.jsonl`,
bound to the canonical vacancy's text hash. The versioned local taxonomy is a
curated technology vocabulary with categories and spelling aliases, **not**
an exhaustive list, an ESCO/O*NET mapping, or a trained extractor. Search by
name, alias (for example ReactJS), or category in the mapping control.
AngularJS is distinct from Angular; ORM is distinct from frameworks such as
Hibernate. Existing v1 labels remain readable with their original version.
Unmapped mentions are retained for later taxonomy curation. Rebuilding the
canonical dataset after changing a role span will make its old skill label
stale until you review it; this is intentional. Do not expose the private
review API publicly.

To prepare optional model proposals before reviewing:

```bash
make install-suggestions
make skill-suggest
```

The first run downloads the GLiNER small checkpoint into ignored
`models/artifacts/huggingface/` and performs CPU inference locally. Email text
is not sent to an inference service. Proposals and their checkpoint revision,
threshold and run ID stay in ignored `data/annotations/skill_suggestions.jsonl`
and its manifest. The command refuses to replace an existing run unless you
use `make skill-suggest FORCE=1`; subsequent runs preserve the five pilot role
IDs. Long role descriptions use overlapping windows, and only exact source
spans survive validation. Proposals combine GLiNER with bounded vocabulary
matches; known overlapping phrases prefer the longer explicit term. Ambiguous
C, R and Go vocabulary matches require nearby programming context. Vocabulary
matches have no model score and can still be wrong. Mapping uses local aliases;
unrecognized terms remain unmapped. Requirement evidence is left unclear for
the reviewer to assess.

If **Show model suggestions** is disabled outside the manual pilot, no current
proposal file is available for that role. Finish `make skill-suggest`, then
refresh the page. If the dataset changed, regenerate with `FORCE=1`. The model
command now prints its loading and inference stages; checkpoint downloads can
take several minutes. This action never changes saved human labels.

In the skill workspace, the first five roles form a small manual pilot and
their proposals stay hidden through the API. On other roles, choose **Show
model suggestions**, then add, dismiss or edit individual proposals. Viewing
proposals records the label as assisted, even if all proposals are dismissed.
Every saved label still requires a deliberate reviewer decision. This pilot
is a quick development check; final performance still needs the untouched
holdout and independent annotation.

## After completing the skill review

```bash
make skill-evaluate
make skill-export
```

Evaluation writes private `data/annotations/skill_evaluation.json` and
`skill_curation_queue.json`. It validates source hashes and frozen partitions,
checks boundaries and obvious alias mapping conflicts, and flags unlabelled
vocabulary occurrences for a source reread. Flags are not automatic corrections:
degrees, contextual references and compound phrases require human judgement.
Unmapped terms remain intact for vocabulary curation. Metrics use exact Unicode
span boundaries and include roles marked **No explicit skills** as negatives.

The five blind-pilot roles, other manual reviews and model-assisted reviews are
reported separately. Assisted agreement is **not independent accuracy**. These
diagnostics evaluate the hybrid GLiNER/vocabulary proposal system, not raw GLiNER
alone; they are provisional until the human labels are adjudicated. Requirements
are not scored because the proposal layer intentionally leaves them unclear.

Export requires every eligible role to have a completed decision. It creates an
immutable, content-addressed folder in `data/processed/skill_datasets/`, containing
`independent.jsonl`, `assisted.jsonl`, the vocabulary, curation queue and a hashed
manifest. Exact source text, provenance, observation/posting-date distinctions,
review method and original partitions are preserved. Repeating unchanged inputs
verifies and reuses the snapshot; revised inputs create a new version. Human
labels and frozen holdout assignments are never overwritten.

This is an annotation snapshot, not automatic training readiness. The initial
20 roles are development data: **do not randomly resplit them into train/test**.
Resolve label and vocabulary questions, collect reviewed train-pool vacancies,
and independently annotate the untouched holdout before a final benchmark.

## Data privacy

Raw email archives, CVs, extracted personal information, generated datasets and
model artifacts must not be committed. Only anonymised synthetic fixtures may
be stored in Git. See `data/README.md` for the data-zone conventions.
## Training data review

For separate development/training queues, vocabulary curation, and the
email → verified role → skill annotation workflow, see
[the training review guide](docs/training-review.md).

## Local extraction workflow (Sprint 2)

```bash
docker compose up -d db
make migrate
make import-vacancies
make dev-engine-backend
# In a separate terminal:
make dev-frontend
```

If a backend already occupies port 8000, stop it in its own terminal before
starting `dev-engine-backend`. This command enables the local review/extraction
routes and retains the optional model dependencies. In the sidebar, select
**Extraction → Run & inspect results**. Choose a role and method, run it,
then select a saved mention to highlight its exact source evidence. Runs are
stored in PostgreSQL with source hashes, taxonomy/model versions and latency;
repeating the importer leaves existing records unchanged. Changed source or
taxonomy records are rejected rather than silently overwritten.

The importer validates the canonical and frozen-split checksums and rejects
holdout sources. All verified vacancies are stored, while only non-duplicate
tech vacancies are shown for extraction. Human skill labels remain separate
private files. Do not inspect predictions while collecting blind labels: such
reviews cannot subsequently be described as independent evaluation.

Dictionary extraction needs no model weights. GLiNER and hybrid use the pinned
local CPU checkpoint already downloaded by `make skill-suggest`; runtime
inference is offline. A missing cache or dependency produces an error, not an
empty successful run. No fine-tuning has occurred. The workflow is disabled in
production and requires a development opt-in (`EXTRACTION_WORKFLOW_ENABLED`
or `ANNOTATION_REVIEW_ENABLED`); this is not authentication or public deployment.

```bash
make baseline-evaluate
```

This creates a new ignored report under
`data/processed/baseline_experiments/<run-id>/report.json`. It compares dictionary,
raw pretrained GLiNER and hybrid using **all completed manual development labels**,
including negative roles. Assisted labels are excluded from the accuracy cohort;
the holdout is never evaluated here. Reports include exact-span precision,
recall/F1, normalization accuracy, error offsets, input/code/weights fingerprints
and package versions. They are development diagnostics, not final test results.

Backend CI now uses PostgreSQL for synthetic integration tests and validates the
migrations. Locally, set `TEST_DATABASE_URL` to a disposable PostgreSQL instance
to include those tests in `make test-backend`; they create and remove only their
own UUID-named schemas. With no test URL those three integration tests are skipped.

## Offline boundary comparison

To compare the existing and revised splitters on a frozen development subset,
run `make boundary-benchmark`. See [offline benchmark instructions](docs/boundary-benchmark.md)
for the prediction JSONL contract and later external-model import. This command
does not send email text to any provider.

## Student sign-in and career explorer

The signed-in student pathway and private admin workbench are described in
[authentication and user-flow setup](docs/authentication-and-user-flow.md).
Configure the Clerk keys in the ignored root `.env`, apply migrations, then
start the backend and frontend. The public market corpus is still a separate
data-acquisition step; the explorer shows an honest empty state until one is
imported and processed.
