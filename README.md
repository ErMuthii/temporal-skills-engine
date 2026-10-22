# Temporal Skills Engine

A final-year Computer Science prototype for exploring **explicit technical-skill mentions in dated job postings**. The current student-facing analysis uses a bounded international OpenJobData cohort. The Kenyan university job-alert workflow is a separate, private development track.

The system reports what appears in the selected postings. It does not measure all vacancies, verified employer requirements, hires, or a person's competence.

## Current status (19 October 2026)

| Area | Status |
| --- | --- |
| Public source | Pinned OpenJobData revision; 438 of 438 source files verified |
| Frozen analysis cohort | 109,814 deduplicated observed postings dated June–September 2026 |
| Skill extraction | Completed dictionary and alias batch using the v4 vocabulary of 218 tracked terms |
| Application | Clerk sign-in, FastAPI, PostgreSQL, React student explorer, and a private admin workbench |
| Evidence | Monthly posting counts and percentages, pathway and country filters, exact source phrases, and source links where available |
| Evaluation | Functional and integrity tests exist; the disjoint 200-posting skill test set awaits exhaustive independent labels |
| Deployment | Local development prototype; no public production deployment |

The v4 batch processed every posting in the four-month cohort; 11,559 postings had no tracked skill match and remain in the denominators. A skill's monthly percentage is **distinct eligible postings mentioning it ÷ all eligible postings in that month and filter × 100**. Repeated mentions within one posting count once. Comparisons are withheld for incomplete periods or when either adjacent period has fewer than 30 eligible postings.

These are provisional, source-specific observations. Role eligibility, geography, vocabulary coverage, and extraction accuracy still need independent evaluation. The earlier Kenya-focused proposal and its personalised learning-roadmap objective are **not** claims about the current student-facing prototype. The explorer's “investigate next” list ranks observed skills a user has not marked as known; it is not a validated career-fit model.

See the [frozen corpus audit](docs/global-corpus-audit.md), [v4 vocabulary and evaluation record](docs/skill-scope-and-onet-staging.md), and [product boundaries](PRODUCT.md). A proposed scope change, from monthly trends to pooled-cohort skill profiles and gap analysis, is recorded in [ADR 0002](docs/decisions/0002-pooled-cohort-skill-profiles.md); nothing it describes is implemented yet.

## Architecture

```text
OpenJobData files -> verified posting lifecycles -> PostgreSQL
                  -> versioned skill extraction -> monthly aggregates
                  -> FastAPI -> signed-in React explorer

Private Kenyan email -> local review and annotation workbench
```

The application is a modular monolith: Python 3.12/FastAPI, PostgreSQL 16, React/TypeScript/Vite, Clerk for individual sign-in, and Docker Compose for local services. Large corpora, private labels, credentials, and generated model artifacts are deliberately excluded from Git.

## Run the application from a fresh clone

These steps run the application and its database. **A fresh clone starts without the large market corpus**, so the explorer will show a prepared/empty state until data is imported.

### Prerequisites

- Git and Docker with the Compose plugin.
- A Clerk development application for sign-in. Allow `http://localhost:5173` and `http://127.0.0.1:5173` as local frontend origins. Enable the sign-in methods you intend to test.
- Access to this repository's **`development` branch**. The `main` branch is the earlier environment bootstrap.

### Docker setup

```sh
git clone --branch development https://github.com/ErMuthii/temporal-skills-engine.git
cd temporal-skills-engine
cp .env.example .env
```

Edit the ignored `.env` file. Set `VITE_CLERK_PUBLISHABLE_KEY` and `CLERK_SECRET_KEY` from the **same** Clerk development instance. Set a local `POSTGRES_PASSWORD`; if you will run host-side Makefile database commands, update `DATABASE_URL` to use the same password. Keep `CLERK_AUTHORIZED_PARTIES` and `CORS_ORIGINS` aligned with the frontend origin you use. Never commit `.env`.

```sh
docker compose up --build -d
docker compose exec backend uv run alembic upgrade head
docker compose ps
```

Open [the app](http://localhost:5173), [API documentation](http://localhost:8000/docs), or [the health endpoint](http://localhost:8000/health). Sign up through Clerk. An administrator can add their own Clerk user ID to `ADMIN_CLERK_USER_IDS` in `.env` and restart the backend; the private review routes also require their development-only feature flag. See the [authentication guide](docs/authentication-and-user-flow.md).

Stop the stack with `docker compose down`. Do not add `-v` unless you intend to delete the local PostgreSQL volume.

### Local backend/frontend alternative

Use this route when you want hot reload outside containers. It additionally needs [uv](https://docs.astral.sh/uv/), Python 3.12, Node.js 22.12+ or 24+, pnpm 11.19, and Docker for PostgreSQL. Configure `.env` as above.

```sh
make bootstrap
docker compose up -d db
make migrate
```

Run `make dev-backend` and `make dev-frontend` in **separate terminals**. Use one backend and one frontend on ports 8000 and 5173; stop a full Compose app stack before using these host processes.

## Reproduce the current market analysis

The exact 109,814-posting result cannot be recreated from GitHub alone. The repository excludes approximately 52 GB of source files, the frozen corpus and extraction outputs, the generated v4 taxonomy snapshot, and private review artifacts. The manifest records checksums and the pinned source revision so an authorised collaborator can verify matching artifacts.

**If the project team supplies the complete frozen corpus and the v4 taxonomy snapshot:**

1. Keep the supplied artifacts outside Git. Check that the corpus folder contains its `manifest.json` and `postings.jsonl`, and that its manifest has `source_complete: true`.
2. Apply the migrations using the setup above.
3. From the repository root, import the verified corpus and run extraction with the matching taxonomy file:

```sh
make global-import CORPUS=/absolute/path/to/frozen-corpus
SKILL_TAXONOMY_FILE=/absolute/path/to/v4-taxonomy.json make global-extract METHOD=dictionary CORPUS_ID=<corpus-id>
make global-report BATCH_ID=<completed-batch-id>
make global-warm-reports BATCH_ID=<completed-batch-id>
```

The importer validates the corpus hashes and rejects changed records. Extraction creates a separate versioned batch; record the returned batch ID and verify that all four monthly processed counts equal their eligible-posting counts. The warm-up caches the all-pathway and six pathway reports in PostgreSQL so choosing a pathway does not repeatedly scan the evidence table. Country-specific reports are cached after their first request. Full extraction can take substantial time.

**To rebuild the source independently:** follow the [Colab and Drive workflow](docs/colab-setup.md), [source/consolidation audit](docs/global-corpus-audit.md), and [vocabulary curation record](docs/skill-scope-and-onet-staging.md). Use the pinned 438-file inventory and verify every checkpoint before consolidating a complete corpus. Recreating the *exact v4* result also requires the reviewed taxonomy snapshot or its decision record. `make global-fetch` and `make global-freeze` describe an earlier Kaggle/Hacker News prototype; they do not reproduce this OpenJobData cohort.

## Tests and development commands

```sh
make test
make lint
make compose-check
make help
```

Backend tests use synthetic fixtures. PostgreSQL integration tests require `TEST_DATABASE_URL` pointing to a disposable PostgreSQL database; without it, those tests are skipped. The tests create and remove isolated UUID-named schemas. Frontend tests and lint use the locked pnpm dependencies.

The private Kenyan email ingestion, boundary review, skill annotation, and development extraction workflows are documented in the [training review guide](docs/training-review.md), [data privacy guide](data/README.md), and [local extraction section](docs/global-workflow.md). Raw mailboxes, CVs, personal identifiers, private labels, database dumps, `.env`, and generated model artifacts must stay out of Git.

## Experiments and comparison features

- [Learned role-eligibility classifier](docs/eligibility-classifier.md): scored on human gold
  against the title rules; nothing changes the frozen corpus.
- [Curriculum gap analysis](docs/curriculum-gap.md): compares course outlines with the skills named
  in postings (admin preview).
- [Learned skill extractor](docs/learned-extractor.md), [silver labelling](docs/silver-labelling.md)
  and [plain-language explanations](docs/explanations.md).

## Remaining work

Independently label and evaluate the reserved skill and role-eligibility samples; resolve known title-rule and vocabulary errors in new versions; test usability with students; complete the final Chapter 5 evidence; and prepare production authentication, account-deletion handling, security review, and deployment. GLiNER and JobBERT experiments are development pilots, not the completed global dictionary batch.
