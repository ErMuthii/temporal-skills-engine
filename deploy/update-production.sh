#!/usr/bin/env bash
# Run on the private repository's Azure deployment runner, after CI passes.
set -euo pipefail
umask 077

revision="${1:?Usage: bash deploy/update-production.sh COMMIT [--check]}"
[[ "$revision" =~ ^[0-9a-f]{40}$ ]] || { echo 'Expected a full commit SHA' >&2; exit 1; }
[[ "$(git rev-parse HEAD)" == "$revision" ]] || { echo 'Checkout revision mismatch' >&2; exit 1; }
shared="${TEMPORAL_APP_ROOT:-$HOME/temporal-analysis-engine}"
state="$HOME/.local/share/temporal-skills"
mkdir -p "$state/releases"
exec 9>"$state/deploy.lock"
flock -n 9 || { echo 'Another deployment is running' >&2; exit 1; }
test -s "$shared/.env.production"
test -s "$shared/models/artifacts/cv-model/pytorch_model.bin"
test -x "$state/backup-production.sh"
test -f "$state/restore-complete.ok"
release="$state/releases/$revision"
if [[ ! -d "$release" ]]; then
  staging="$(mktemp -d "$state/releases/.staging.XXXXXX")"
  # Preserve Git's 644/755 source modes so non-root container users can read COPY'd files.
  # The parent release directory stays private; the env file is linked only afterward.
  git archive "$revision" | tar --extract --preserve-permissions --no-same-owner \
    --file=- --directory="$staging"
  ln -s "$shared/.env.production" "$staging/.env.production"
  # The model is shared with the initial deployment; it is never copied into Git.
  mkdir -p "$staging/models/artifacts"
  ln -s "$shared/models/artifacts/cv-model" "$staging/models/artifacts/cv-model"
  mv "$staging" "$release"
fi
snapshot="$release/deploy/presentation-snapshot.json"
bundle_file=""
retirement_parent="-"
if [[ -f "$snapshot" ]]; then
  read -r MARKET_PRESENTATION_BATCH_ID asset_id asset_sha retirement_parent < <(python3 - "$snapshot" <<'PYDATA'
import json
import re
import sys

with open(sys.argv[1], encoding="utf-8") as stream:
    snapshot = json.load(stream)
batch = snapshot["batch_id"]
parent = snapshot.get("retire_cybersecurity_from")
if not re.fullmatch("[a-f0-9]{64}", batch):
    raise SystemExit("Invalid presentation batch")
if parent is not None and (parent == batch or not re.fullmatch("[a-f0-9]{64}", parent)):
    raise SystemExit("Invalid Cybersecurity retirement parent batch")
asset, sha = "-", "-"
if parent is None:
    asset, sha = snapshot["asset_id"], snapshot["sha256"]
    if not isinstance(asset, int) or asset < 1 or not re.fullmatch("[a-f0-9]{64}", sha):
        raise SystemExit("Invalid presentation asset ID or checksum")
print(batch, asset, sha, parent or "-")
PYDATA
  )
  export MARKET_PRESENTATION_BATCH_ID
fi
dc() {
  docker compose --project-name temporal-skills-engine-production \
    --project-directory "$release" --env-file "$shared/.env.production" \
    -f "$release/compose.production.yaml" -f "$release/deploy/compose.https.yaml" "$@"
}
dc config --quiet
if [[ "${2:-}" == '--check' ]]; then
  echo "Preflight passed for $revision; no containers changed"
  exit 0
fi
[[ "${GITHUB_REF:-}" == 'refs/heads/main' ]] || {
  echo 'Deployments must run from main' >&2; exit 1;
}
previous="$(readlink -f "$state/current-release" 2>/dev/null || true)"
[[ -d "$previous" ]] || previous="$shared"
backend_image=temporal-skills-engine-production-backend:latest
frontend_image=temporal-skills-engine-production-frontend:latest
old_backend="$(docker inspect --format '{{.Image}}' temporal-skills-engine-production-backend-1)"
old_frontend="$(docker inspect --format '{{.Image}}' temporal-skills-engine-production-frontend-1)"
old_batch_pin="$(docker inspect --format '{{json .Config.Env}}' temporal-skills-engine-production-backend-1 | python3 -c '
import json, sys
print(next((value.split("=", 1)[1] for value in json.load(sys.stdin)
            if value.startswith("MARKET_PRESENTATION_BATCH_ID=")), ""))
')"
# Keep image references alive while building their replacements.
docker image tag "$old_backend" "temporal-skills-rollback-backend:$revision"
docker image tag "$old_frontend" "temporal-skills-rollback-frontend:$revision"
restarting=false
rollback() {
  code=$?
  trap - EXIT
  if [[ -n "$bundle_file" ]]; then rm -f -- "$bundle_file"; fi
  if [[ "$code" != 0 ]]; then
    echo 'Deployment failed; restoring previous application images' >&2
    docker image tag "$old_backend" "$backend_image"
    docker image tag "$old_frontend" "$frontend_image"
    if [[ "$restarting" == true ]]; then
      MARKET_PRESENTATION_BATCH_ID="$old_batch_pin" \
        docker compose --project-name temporal-skills-engine-production \
          --project-directory "$previous" --env-file "$shared/.env.production" \
          -f "$previous/compose.production.yaml" -f "$previous/deploy/compose.https.yaml" \
          up -d --no-build --force-recreate --wait --wait-timeout 180 backend frontend edge || true
    fi
    echo 'Database migrations are not automatically reversed. The pre-deploy backup is retained.' >&2
  fi
  exit "$code"
}
trap rollback EXIT
# Sequential builds keep the 2-vCPU/8-GB VM responsive. Existing containers keep serving.
dc build backend
dc build frontend
"$state/backup-production.sh"
dc run --rm --no-deps backend uv run --no-sync alembic upgrade head
if [[ "$retirement_parent" != "-" ]]; then
  dc run --rm --no-deps -T backend uv run --no-sync python - \
    "$retirement_parent" "$MARKET_PRESENTATION_BATCH_ID" <<'PYDATA'
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from skillgap.market.llm_merge import curate_reports

parent, candidate = sys.argv[1:]
with TemporaryDirectory() as directory:
    root = Path(directory)
    (root / "published.json").write_text(json.dumps({"batch_id": parent}), encoding="utf-8")
    batch = curate_reports(root, parent, retire_cybersecurity=True, expected_batch_id=candidate)
    print(f"Verified curated batch {batch}")
PYDATA
  dc run --rm --no-deps -T backend uv run --no-sync python -m skillgap.market.cli \
    warm-reports --batch-id "$MARKET_PRESENTATION_BATCH_ID"
  # Train with the version in backend/uv.lock in a temporary uv environment.
  dc run --rm --no-deps -T -e OPENBLAS_NUM_THREADS=1 backend \
    uv run --no-sync --with 'scikit-learn==1.9.1' python -m skillgap.market.cli \
    pathway-model --batch-id "$MARKET_PRESENTATION_BATCH_ID"
elif [[ -f "$snapshot" ]]; then
  : "${PRESENTATION_ASSET_TOKEN:?The GitHub runner token is needed to fetch the snapshot}"
  bundle_file="$(mktemp "$state/.learning-tasks.XXXXXX")"
  curl --fail --silent --show-error --location --retry 3 \
    --header "Authorization: Bearer $PRESENTATION_ASSET_TOKEN" \
    --header "Accept: application/octet-stream" \
    --output "$bundle_file" \
    "${GITHUB_API_URL:-https://api.github.com}/repos/$GITHUB_REPOSITORY/releases/assets/$asset_id"
  printf '%s  %s\n' "$asset_sha" "$bundle_file" | sha256sum --check --status
  dc run --rm --no-deps -T backend uv run --no-sync python -m skillgap.market.cli \
    learning-tasks --batch-id "$MARKET_PRESENTATION_BATCH_ID" \
    --import-snapshot /dev/stdin < "$bundle_file"
  rm -f -- "$bundle_file"
  bundle_file=""
fi
if [[ "$retirement_parent" != "-" ]]; then
  dc run --rm --no-deps -T backend uv run --no-sync python - \
    "$retirement_parent" "$MARKET_PRESENTATION_BATCH_ID" <<'PYDATA'
import asyncio
import sys

from skillgap.database.session import SessionFactory
from skillgap.market.learning_task_bundle import project_learning_tasks
from skillgap.market.learning_task_store import learning_snapshot_ready
from skillgap.market.pathway_model import load_pathway_model
from skillgap.market.statistics import trend_report

async def verify(parent, candidate):
    async with SessionFactory() as session:
        prepared = await project_learning_tasks(session, parent, candidate)
        print(f"Learning tasks prepared: {prepared['state']}")
        assert await learning_snapshot_ready(session, candidate)
        assert await load_pathway_model(session, candidate) is not None
        for role in (None, "cybersecurity"):
            old = await trend_report(session, parent, role=role)
            new = await trend_report(session, candidate, role=role)
            assert new["corpus_id"] == old["corpus_id"]
            assert new["total_postings"] == old["total_postings"] > 0
            old_counts = {item["skill_id"]: item["unique_postings"] for item in old["skills"]}
            new_counts = {item["skill_id"]: item["unique_postings"] for item in new["skills"]}
            retired = set(new["extraction_config"]["reporting_retired_domain_ids"])
            assert "skill:cybersecurity" in retired
            assert new_counts == {key: val for key, val in old_counts.items() if key not in retired}
            assert new_counts["skill:siem"] and new_counts["skill:cissp"]
            print(f"{role or 'All postings'}: {new['total_postings']:,} postings, "
                  f"{len(retired)} umbrella skill IDs removed")

asyncio.run(verify(*sys.argv[1:]))
PYDATA
fi
restarting=true
dc up -d --no-build --wait --wait-timeout 180 db backend frontend edge
dc exec -T backend python - <<'PY'
import json, time, urllib.request
for _ in range(60):
    with urllib.request.urlopen('http://localhost:8000/health', timeout=5) as response:
        health = json.load(response)
    if health['status'] == 'healthy' and health.get('cv_model', {}).get('state') == 'ready':
        print('API and CPU CV model are healthy')
        break
    time.sleep(2)
else:
    raise SystemExit('CV model did not become ready')
PY
if [[ -f "$snapshot" ]]; then
  dc exec -T backend uv run --no-sync python - <<'PYDATA'
import asyncio
from time import monotonic

from skillgap.core.config import settings
from skillgap.database.session import SessionFactory
from skillgap.market.learning_task_store import learning_snapshot_ready, learning_task_report

async def verify():
    async with SessionFactory() as session:
        batch = settings.market_presentation_batch_id
        assert batch and await learning_snapshot_ready(session, batch)
        for skill, role in [("skill:python", "data_ai"), ("skill:aws", "infrastructure")]:
            start = monotonic()
            report = await learning_task_report(session, batch, skill, role=role)
            assert report["state"] == "available" and report["matching_postings"] > 1_000
            print(f"{skill} ready: {report['matching_postings']:,} postings ({monotonic()-start:.2f}s)")

asyncio.run(verify())
PYDATA
fi
# Test HTTPS through Caddy as well as container-local health.
curl --fail --silent --show-error --retry 3 --retry-delay 2 \
  https://skills.ericmuthii.dev/api/v1/health > /dev/null
ln -sfn "$release" "$state/current-release"
printf '%s\n' "$revision" > "$shared/DEPLOYED_REVISION"
trap - EXIT
echo "Deployed $revision successfully"
echo "Active release: $release"
