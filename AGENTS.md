# Agent working agreement

## Architecture

- Keep the application a modular monolith. Do not introduce a microservice or a
  new datastore without an architecture decision record.
- Keep HTTP concerns in `backend/src/skillgap/api`, business orchestration in
  services, persistence in database repositories, and data transformations in
  the ingestion/preprocessing/extraction pipeline modules.
- PostgreSQL is the source of truth. Knowledge-graph projections should first be
  derived from relational nodes and edges rather than introducing Neo4j.

## Required checks

- Backend changes: `make test-backend` and `cd backend && uv run ruff check .`
- Frontend changes: `make test-frontend` and `pnpm --dir frontend lint`
- Environment changes: `make compose-check`

## Data and privacy

- Never commit raw MBOX files, CVs, email addresses, phone numbers, private job
  alerts, database dumps, generated model artifacts, or `.env` files.
- Tests must use synthetic fixtures.
- Preserve source provenance and collection timestamps through every data layer.

## Git

- Keep `main` deployable after the environment bootstrap.
- Perform subsequent implementation on a development or focused feature branch.
- Do not commit generated data or dependency directories.
