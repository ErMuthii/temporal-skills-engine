#!/usr/bin/env bash
set -euo pipefail

repo_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
backup_dir="$repo_dir/backups"
timestamp="$(date +%Y%m%d-%H%M%S)"
backup_file="$backup_dir/skillgap-$timestamp.sql"

mkdir -p "$backup_dir"
cd "$repo_dir"

docker compose exec -T db pg_dump \
  --username "${POSTGRES_USER:-skillgap}" \
  --dbname "${POSTGRES_DB:-skillgap}" > "$backup_file"

chmod 600 "$backup_file"
echo "Database backup written to $backup_file"
