# Private remote skill review

The administrator workbench is reachable from another network through **Tailscale Serve**, private to devices permitted by this tailnet. Do not use Tailscale Funnel, a public reverse proxy, or an open router port for the development workbench. The current private setup is separate from the local 5173/8000 development pair.

## Prerequisites

1. Install Tailscale on this Mac and the personal phone or laptop used for review. Sign both into the same private tailnet; keep device approval/ACLs restricted.
2. Keep this Mac awake, PostgreSQL, the private backend on `127.0.0.1:8001`, and private Vite on `127.0.0.1:5174` running. PostgreSQL and the local 8000/5173 pair also use loopback-only listeners.
3. Do not share `.env`, Clerk keys, source postings, or review exports. Confirm `ADMIN_CLERK_USER_IDS` contains only the administrator's Clerk user ID.
4. Run `make migrate` once so candidate decisions have an append-only PostgreSQL table.

## Current private setup and restart

The verified hostname is `wanjikus.tail7b0e02.ts.net`. To avoid interrupting the existing local development page on port 5173, the private Serve route currently proxies a separate Vite instance on `127.0.0.1:5174`, which in turn proxies API calls to a separate backend on `127.0.0.1:8001`. Its backend authorizes the two 5173 local origins, the exact `http://127.0.0.1:5174` review origin, and `https://wanjikus.tail7b0e02.ts.net` as Clerk parties. The existing local app remains on ports 5173/8000. PostgreSQL and both APIs are bound to loopback. No Tailscale Funnel is enabled.

If these processes stop after a reboot, restart the private pair in separate terminals from the repository root. The repository's private `.env` supplies the Clerk keys and admin user ID; do not copy them into shell history. The separate backend explicitly authorizes the exact Tailscale HTTPS origin, and Vite allowlists only that hostname. Do not use wildcard authorization:

```sh
cd backend
ANNOTATION_REVIEW_ENABLED=true \
CLERK_AUTHORIZED_PARTIES='["http://localhost:5173","http://127.0.0.1:5173","http://127.0.0.1:5174","https://wanjikus.tail7b0e02.ts.net"]' \
uv run uvicorn skillgap.api.main:app --host 127.0.0.1 --port 8001
```

```sh
PATH="/Users/EricMuthii/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin:/Users/EricMuthii/.cache/codex-runtimes/codex-primary-runtime/dependencies/bin/fallback:$PATH" \
TAILSCALE_ALLOWED_HOST=wanjikus.tail7b0e02.ts.net VITE_API_PROXY_TARGET=http://127.0.0.1:8001 \
pnpm --dir frontend dev --host 127.0.0.1 --port 5174 --strictPort
```

Confirm `tailscale serve status` still maps HTTPS to `http://127.0.0.1:5174`. If the mapping is absent, enable only private Serve with `tailscale serve --bg http://127.0.0.1:5174`. Open `https://wanjikus.tail7b0e02.ts.net/admin/global/vocabulary` for candidate decisions, or `https://wanjikus.tail7b0e02.ts.net/admin/global/test-skills` for the blind test review, on a device in the same tailnet. The page being reachable is not enough: verify Clerk sign-in and a successful admin request. A regular signed-in user must be denied by the admin API. If Clerk sign-in fails after a domain change, configure that exact origin in Clerk; do not disable the server-side party check.

To stop remote access, run `tailscale serve --https=443 off` and verify the mapping is gone with `tailscale serve status`. Do not use `tailscale serve reset` if this device serves unrelated private services.

## Review data boundaries

The candidate queue displays three excerpts per term from the frozen discovery corpus. It does not send the untouched 200-posting test sample or full raw job descriptions to the remote browser. The separate blind test-review page does send each selected held-out posting's source text to the authenticated administrator's browser, but excludes all extractor predictions. Do not open it on an untrusted device. Saving an approve/merge/reject vocabulary decision only updates the review table. A separate, versioned promotion and complete re-extraction must happen before any public trend changes.

For faster remote work, the admin page now has **Preview bulk decisions**. The
current Groq pass sends candidate names and opaque IDs only, never the displayed
excerpts. The bulk preview selects pending, high-confidence name-only proposals
at the page's minimum-posting threshold, excludes uncertain and quarantined
terms, caps the batch at 200, and lists the intended add/reject action for
every name, including deterministic alias merges into existing skills.
Confirming records these as **model-assisted, not individually
context-verified** decisions against the logged-in Clerk admin identity. A
stale preview cannot be resubmitted. Do not mistake bulk confirmation for
independent accuracy validation; review the preview and audit ambiguous names.

Tailscale references: [Serve overview](https://tailscale.com/docs/features/tailscale-serve), [Serve CLI](https://tailscale.com/docs/reference/tailscale-cli/serve). Clerk reference: [authorizedParties](https://clerk.com/docs/guides/development/deployment/production#configure-authorizedparties-for-secure-request-authorization).

## Blind skill-extraction test review

The administrator-only `/admin/global/test-skills` page opens the pinned,
untouched 200-posting extraction test sample. It shows the source title, date,
and description but never returns model predictions, prediction counts, or
stratum hints from the private sample file. The page is served only when the
development review API has `ANNOTATION_REVIEW_ENABLED=true`; production returns
404, and an ordinary user cannot access the admin route. Restart the private
backend after adding this route if it was launched without `--reload`.

For each posting, decide whether it is a digital tech role. For technical
postings, select every *explicit* technical skill, tool, or specific method in
the description. Select the smallest exact text span; the optional taxonomy
selector maps that surface to a pinned v4 term. Leave it **Unmapped** when the
term is outside that taxonomy. Do not infer skills from the title, and do not
mark broad pathways or soft skills as technical skill spans. A technical
posting may have zero explicit spans; confirm that the entire description was
checked before saving. The server validates Unicode code-point offsets and
refuses stale source hashes or revisions.

Progress is saved atomically under the ignored frozen sample directory as
`human-reviews.jsonl`; it is never written to the source `sample.jsonl` or
public market database. **Export labels** downloads a partial backup at any
time. The evaluator requires all 200 postings to be reviewed before computing
final metrics. These human labels are for evaluation only, not model tuning.
