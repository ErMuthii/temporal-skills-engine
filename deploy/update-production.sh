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
# Keep image references alive while building their replacements.
docker image tag "$old_backend" "temporal-skills-rollback-backend:$revision"
docker image tag "$old_frontend" "temporal-skills-rollback-frontend:$revision"
restarting=false
rollback() {
  code=$?
  trap - EXIT
  if [[ "$code" != 0 ]]; then
    echo 'Deployment failed; restoring previous application images' >&2
    docker image tag "$old_backend" "$backend_image"
    docker image tag "$old_frontend" "$frontend_image"
    if [[ "$restarting" == true ]]; then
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
# Test HTTPS through Caddy as well as container-local health.
curl --fail --silent --show-error --retry 3 --retry-delay 2 \
  https://skills.ericmuthii.dev/api/v1/health > /dev/null
ln -sfn "$release" "$state/current-release"
printf '%s\n' "$revision" > "$shared/DEPLOYED_REVISION"
trap - EXIT
echo "Deployed $revision successfully"
echo "Active release: $release"
