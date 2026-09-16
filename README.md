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

The splitter is intentionally conservative. Explicit numbered or labelled job
headings can produce multiple candidates; otherwise it emits one low-confidence
fallback and a review issue instead of inventing vacancy boundaries.

## Data privacy

Raw email archives, CVs, extracted personal information, generated datasets and
model artifacts must not be committed. Only anonymised synthetic fixtures may
be stored in Git. See `data/README.md` for the data-zone conventions.
