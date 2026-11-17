# Temporal Skills Engine

A final-year Computer Science prototype for **evidence-backed skill-gap analysis**: which technical skills a bounded set of dated tech job postings name, and how a student's own skills compare. The student-facing analysis uses a versioned international OpenJobData cohort dated January 2025–October 2026; month-to-month change is shown as secondary context. October coverage is partial, ending on 13 October. The Kenyan university job-alert workflow is a separate, private development track.

The system reports what appears in the selected postings. It does not measure all vacancies, verified employer requirements, hires, readiness, or a person's competence.

## Current status (17 November 2026)

| Area | Status |
| --- | --- |
| Public source | Pinned OpenJobData revision; 438 of 438 source files verified |
| Published analysis cohort | 194,004 unique postings dated January 2025–October 2026; 23,575 additions, 12,889 LLM updates and 618 non-tech exclusions from the 171,047-posting baseline |
| Skill extraction | 36,464 postings use accepted LLM extractions; 157,540 retain dictionary extraction. Full structured JSON and source evidence remain versioned in PostgreSQL; one-off discovered phrases stay outside the reporting vocabulary |
| Student application | Clerk sign-in; Explore, Skills, My skills and My gap report pages; CV upload with confirmation; a downloadable PDF gap report |
| Specific roles | 31 roles under the six selectable pathways; the merged batch uses title rules. Pinned JobBERT-v2 remains available for offline role assignment; title labels still need independent review |
| Evaluation | Functional, integrity and PostgreSQL integration tests; held-out checks for learn-alongside (hit@5) and pathway similarity (macro-F1); the disjoint 200-posting skill test set and a role sample still await independent labels |
| Deployment | Azure production configuration, HTTPS, public-market export and deployment checks prepared; public rollout and cloud performance checks pending |

A skill's **pooled share** is **distinct eligible postings naming it across every complete month ÷ all eligible postings in those months and filters × 100**. A posting counts once however often it names a skill, and postings with no tracked skill stay in the denominators. Shares are withheld unless extraction finished for every month and the filter has at least 30 postings. Monthly shares and adjacent-month changes use the same rules per month, and comparisons are withheld when either month is incomplete or under 30 postings.

These are provisional, source-specific observations. Role eligibility and labels, geography, vocabulary coverage, and extraction accuracy still need independent evaluation. Coverage in the gap report is overlap with the skills postings name most often, not readiness; the "closest pathways and roles" ranking says which postings a student's skills resemble, not which career fits them. The scope change from monthly trends to pooled profiles and gap analysis, with its evaluation results and open questions, is recorded in [ADR 0002](docs/decisions/0002-pooled-cohort-skill-profiles.md). See also the [frozen corpus audit](docs/global-corpus-audit.md), the [v5 skill kinds review](docs/skill-kinds-v5-review.md) and the [product boundaries](PRODUCT.md).

## What students see

- **Explore** starts from the student's own skills: upload a CV (PDF, Word or text) and confirm the skills it names, choose the pathway they are aiming for, and see the skills those postings name most often across every month combined, with their own marked. Last month's risers and fallers follow as context.
- **Skills** ranks every skill by pooled share, with a monthly sparkline beside each. One detail panel shows the pooled figure, the monthly chart, a checked plain-language summary and real source excerpts. A bubble overview is optional, and choosing a month shows that month alone.
- **My skills** manages the list of skills a student has marked.
- **My gap report** compares those skills with the 30 most named in the target pathway or role, ranks the closest pathways and roles, and offers the full report as an A4 PDF: every gap, skills often named alongside the student's, postings they already mostly match (dated, may be closed), and the method, limits and provenance.

A CV is read in memory for one request and never stored; only the skills a student confirms are saved.

## Architecture

```text
OpenJobData files -> TF-IDF screening -> offline LLM extraction
                  -> merge with baseline dictionary extraction -> PostgreSQL
                  -> versioned skill extraction -> monthly aggregates and pooled profiles
                  -> posting skill sets, skill pairs, role profiles (derived per batch)
                  -> FastAPI (incl. CV matching and the PDF report) -> signed-in React explorer

Posting titles -> title rules + pinned JobBERT-v2 -> versioned specific roles

Private Kenyan email -> local review and annotation workbench
```

The application is a modular monolith: Python 3.12/FastAPI, PostgreSQL 16, React/TypeScript/Vite, Clerk for individual sign-in, and Docker Compose for local services. Large corpora, private labels, credentials, and generated model artifacts are deliberately excluded from Git.

## Run the application from a fresh clone

These steps run the application and its database. **A fresh clone starts without the large market corpus**, so the explorer will show a prepared/empty state until data is imported.

### Prerequisites

- Git and Docker with the Compose plugin.
- A Clerk development application for sign-in. Allow `http://localhost:5173` and `http://127.0.0.1:5173` as local frontend origins. Enable the sign-in methods you intend to test.
- Access to this repository's **`development` branch**. The `main` branch receives reviewed releases from `development`.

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

## Reproduce the market analysis

For the current merged cohort, see the [merge policy](docs/llm-cohort-merge.md),
[report performance](docs/market-report-performance.md) and [Azure deployment guide](docs/deploy-azure.md).
The deployment guide transfers the published data and stored models separately from code.
A fresh clone does not contain the 194,004-posting database.

The historical 109,814-posting result cannot be recreated from GitHub alone. The repository excludes approximately 52 GB of source files, the frozen corpus and extraction outputs, the generated v4 taxonomy snapshot, and private review artifacts. The manifest records checksums and the pinned source revision so an authorised collaborator can verify matching artifacts.

**If the project team supplies the complete frozen corpus and the v4 taxonomy snapshot:**

1. Keep the supplied artifacts outside Git. Check that the corpus folder contains its `manifest.json` and `postings.jsonl`, and that its manifest has `source_complete: true`.
2. Apply the migrations using the setup above.
3. From the repository root, import the verified corpus and run extraction with the matching taxonomy file:

```sh
make global-import CORPUS=/absolute/path/to/frozen-corpus
SKILL_TAXONOMY_FILE=/absolute/path/to/v4-taxonomy.json make global-extract METHOD=dictionary CORPUS_ID=<corpus-id>
make global-report BATCH_ID=<completed-batch-id>
make roles-assign CORPUS_ID=<corpus-id>
make global-warm-reports BATCH_ID=<completed-batch-id>
```

The importer validates the corpus hashes and rejects changed records. Extraction creates a separate versioned batch and stores the exact vocabulary it used; record the returned batch ID and verify that all four monthly processed counts equal their eligible-posting counts. A batch extracted before that store existed needs `make vocab-register TAXONOMY=/absolute/path/to/taxonomy.json` once before CVs can be matched against it. `make roles-assign` assigns specific roles from titles (pinned JobBERT-v2 is downloaded to the ignored model folder on first use; `RULES_ONLY=1` skips it). The warm-up caches the all-pathway and six pathway reports and derives the per-posting skill sets, pathway skill pairs and role profiles, so pages do not repeatedly scan the evidence table. Country-specific reports are cached after their first request. Full extraction can take substantial time.

The held-out checks recorded in ADR 0002 are reproduced with `make cooccurrence-eval BATCH_ID=<batch>` and `make nearest-eval BATCH_ID=<batch>`; their outputs stay in ignored `data/processed`.

**To rebuild the source independently:** follow the [Colab and Drive workflow](docs/colab-setup.md), [source/consolidation audit](docs/global-corpus-audit.md), and [vocabulary curation record](docs/skill-scope-and-onet-staging.md). Use the pinned 438-file inventory and verify every checkpoint before consolidating a complete corpus. Recreating the *exact v4* result also requires the reviewed taxonomy snapshot or its decision record. `make global-fetch` and `make global-freeze` describe an earlier Kaggle/Hacker News prototype; they do not reproduce this OpenJobData cohort.

## Tests and development commands

```sh
make test
make lint
make compose-check
make help
```

Backend tests use synthetic fixtures, including synthetic CVs. PostgreSQL integration tests require `TEST_DATABASE_URL`; without it, those tests are skipped. The tests create and remove isolated UUID-named schemas. Frontend tests and lint use the locked pnpm dependencies.

The private Kenyan email ingestion, boundary review, skill annotation, and development extraction workflows are documented in the [training review guide](docs/training-review.md), [data privacy guide](data/README.md), and [local extraction section](docs/global-workflow.md). Raw mailboxes, CVs, personal identifiers, private labels, database dumps, `.env`, and generated model artifacts must stay out of Git.

## Experiments and comparison features

- [Broad first-pass tech classifier](docs/broad-tech-classifier.md): mixed raw-source training
  data, resumable Groq labels with inclusive tech scope, and a CPU TF-IDF/logistic model.
- [Broad tech extraction plan](docs/tech-extraction-plan.md): inclusive JSON contract,
  measured archive text volume, and offline batch API/GPU cost scenarios.
- [Learned role-eligibility classifier](docs/eligibility-classifier.md): scored on human gold
  against the title rules; nothing changes the frozen corpus.
- [Curriculum gap analysis](docs/curriculum-gap.md): compares course outlines with the skills named
  in postings (admin preview).
- [Learned skill extractor](docs/learned-extractor.md), [silver labelling](docs/silver-labelling.md)
  and [plain-language explanations](docs/explanations.md).

## Remaining work

Independently label and evaluate the reserved skill and role-eligibility samples and a 300-title role sample; evaluate CV extraction on a labelled synthetic CV set; resolve known title-rule and vocabulary errors in new versions; decide the open questions in ADR 0002 (learn-alongside on My skills, CV titles through JobBERT); test usability with students; complete the final Chapter 5 evidence; and prepare production authentication, account-deletion handling, security review, and deployment. GLiNER is not the extraction behind the published figures; the fine-tuned model can read uploaded CVs per request (see [docs/cv-model.md](docs/cv-model.md)), and the pathway ranking runs a stored classifier per request (see [docs/pathway-classifier.md](docs/pathway-classifier.md)).
