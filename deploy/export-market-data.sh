#!/usr/bin/env bash
# Export public market data and derived reports, excluding private email workspaces
# and development user preferences. Run against LOCAL development Compose only.
set -euo pipefail
umask 077
project_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$project_root"
output_path="${1:-backups/market-data.dump}"
if [[ -e "$output_path" ]]; then
  echo "Refusing to overwrite $output_path; choose a new filename." >&2
  exit 1
fi
mkdir -p "$(dirname "$output_path")"
temporary_path="$(mktemp "$(dirname "$output_path")/.market-export.XXXXXX")"
trap 'rm -f "$temporary_path"' EXIT
tables=(
  market_corpora market_postings market_extraction_batches
  skill_vocabularies skills skill_relation_builds skill_entities skill_relations
  market_posting_extractions market_skill_evidence
  market_posting_skill_sets market_skill_set_builds
  market_skill_pairs market_skill_pair_builds
  market_role_versions market_posting_roles market_role_profiles
  market_pathway_models market_skill_usage_builds market_skill_usage
  market_trend_cache market_explanation_cache
)
dump_arguments=(--format=custom --data-only --no-owner --no-acl --strict-names)
for table in "${tables[@]}"; do dump_arguments+=(--table="public.$table"); done
docker compose exec -T db sh -c \
  'exec pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" "$@"' \
  sh "${dump_arguments[@]}" > "$temporary_path"
test -s "$temporary_path"
mv "$temporary_path" "$output_path"
trap - EXIT
printf 'Saved public market data to %s\n' "$output_path"
du -h "$output_path"
