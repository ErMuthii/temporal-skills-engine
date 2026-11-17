# Authentication and first student workflow

This implementation uses one Clerk application for individual sign-in. Product teams/organizations are **not** enabled. Clerk hosts the credential and social-provider flow; the FastAPI service verifies each session token. PostgreSQL stores only the Clerk user ID, an optional tech pathway focus, and declared known skill IDs. It does not store passwords or social-provider credentials.

## Configure locally

1. In the root, ignored `.env` file, set `VITE_CLERK_PUBLISHABLE_KEY` to the Clerk publishable key and `CLERK_SECRET_KEY` to the secret key from the **same Clerk instance**. Keep the secret out of `frontend/` and Git. `.env.example` is a template only.
2. In the Clerk dashboard, enable email/password and the Google, Apple, and GitHub connections for that instance. Verify each provider in the development instance and configure the allowed local URLs there. The app renders Clerk's enabled options; it does not hard-code social buttons.
3. Start PostgreSQL, then run `make migrate` to apply the account migrations through `0005_optional_user_focus`.
4. Start `make dev-backend` and `make dev-frontend`, then open `http://127.0.0.1:5173/`. New users sign in and explore all observed tech skills immediately; choosing a pathway is optional. If a processed market batch has not been imported, the dashboard explicitly says data is being prepared; it does not fabricate percentages.
5. To designate yourself as the initial admin, sign up in this Clerk application, copy **your Clerk user ID** from its Users dashboard, and set `ADMIN_CLERK_USER_IDS=["user_..."]` in the root `.env`. Restart the backend. Do not use an email address as the allowlist key. `/admin` then becomes visible to that account. To use its email/skill review queues locally, start the backend with `make dev-review-backend`; the existing development-only review flag remains separate from admin identity. The extraction workflow also needs its existing `EXTRACTION_WORKFLOW_ENABLED=true` flag when you intentionally use it.

`CLERK_AUTHORIZED_PARTIES` must contain the actual browser origins where the frontend runs. Defaults cover `localhost:5173` and `127.0.0.1:5173` for local development. Change them for deployment. `CLERK_JWT_KEY` is optional; the backend can authenticate through the Clerk secret key. A missing backend key fails closed with HTTP 503 rather than exposing market data.

## Routes and access

| Route | Purpose | Access |
| --- | --- | --- |
| `/sign-in`, `/sign-up` | Clerk-hosted sign-in components in the app shell | Guest |
| `/` | Search all observed skills, optionally filter by pathway, inspect trends and source evidence, save known skills | Signed-in user |
| `/admin/*` | Email-boundary, skill-label, global eligibility-review, and extraction workbench | Allowlisted Clerk user ID |
| `/api/v1/market/*`, `/api/v1/account/*` | Trend data and private pathway preference | Verified Clerk session token |
| `/api/v1/annotations/*`, `/api/v1/skill-annotations/*`, `/api/v1/extractions/*` | Development review/extraction endpoints | Allowlisted ID **and** existing development feature flag |

The frontend sends a fresh Clerk session token as `Authorization: Bearer ...` on its API requests. The backend checks the signed-in subject and performs the admin allowlist check on every protected admin request. Hiding the admin menu is only a usability detail, not the access control.

## Current product boundaries

- “Sector” means a tech career pathway (software engineering, data/AI, infrastructure, cybersecurity, quality assurance, or mobile development), **not** employer industry.
- Bubble area approximates posting mention share; colors show signed percentage-point change against the prior period. Bubble position has no semantic meaning, and exact values remain available in the ranked list.
- Suggested next skills are an explainable ranking of frequently mentioned skills that the user has not marked as known. They are not career-fit recommendations, model-generated learning plans, or hiring predictions.
- Percentages appear only for fully processed periods. The API separates unique-posting prevalence from repeated mention counts; comparisons require an adequate sample. Evidence excerpts are linked to source postings where a usable URL exists.
- CV upload, email reminders, account deletion synchronization, and production deployment are **not** part of this stage. Before public launch, implement account-deletion handling for the saved preference row, production origin/CORS settings, provider verification, and a security review.
