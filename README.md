# Temporal Skills Engine

A final-year Computer Science capstone for detecting temporal skill gaps in the
Kenyan technology labour market and generating evidence-based learning
recommendations.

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

Open `http://127.0.0.1:5173`, choose **Open local review workspace**, and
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

## Data privacy

Raw email archives, CVs, extracted personal information, generated datasets and
model artifacts must not be committed. Only anonymised synthetic fixtures may
be stored in Git. See `data/README.md` for the data-zone conventions.
