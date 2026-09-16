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

## Data privacy

Raw email archives, CVs, extracted personal information, generated datasets and
model artifacts must not be committed. Only anonymised synthetic fixtures may
be stored in Git. See `data/README.md` for the data-zone conventions.
