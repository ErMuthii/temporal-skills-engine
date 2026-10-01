#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIRECTORY="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIRECTORY="$(dirname "$SCRIPT_DIRECTORY")"
UV_EXECUTABLE="$(command -v uv || true)"

if [[ -z "$UV_EXECUTABLE" && -x "$HOME/.local/bin/uv" ]]; then
  UV_EXECUTABLE="$HOME/.local/bin/uv"
fi

if [[ -z "$UV_EXECUTABLE" ]]; then
  echo "uv was not found. Install it or add it to PATH before running annotation." >&2
  exit 127
fi

exec "$UV_EXECUTABLE" run --project "$PROJECT_DIRECTORY/backend" \
  python -m skillgap.annotation.cli "$@"
