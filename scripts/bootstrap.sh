#!/usr/bin/env bash
set -euo pipefail

repo_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo_dir"

if command -v uv >/dev/null 2>&1; then
  uv_command="uv"
elif [[ -x "$HOME/.local/bin/uv" ]]; then
  uv_command="$HOME/.local/bin/uv"
else
  echo "uv was not found. Install it from https://docs.astral.sh/uv/" >&2
  exit 1
fi

if [[ ! -f .env ]]; then
  cp .env.example .env
  echo "Created .env from .env.example"
fi

(cd backend && "$uv_command" sync --locked --all-groups)
pnpm --dir frontend install --frozen-lockfile

echo "Development dependencies are installed. Run 'make up' to start the stack."
