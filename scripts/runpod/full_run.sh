#!/usr/bin/env bash
set -euo pipefail
cd /workspace/job-extraction
finish() {
  result=$?
  trap - EXIT
  python3 control.py stop
  exit "$result"
}
trap finish EXIT
hours=$(python3 control.py remaining)
python3 -c 'import sys; assert float(sys.argv[1]) > 0, "Paid window expired"' "$hours"
export RCLONE_CONFIG=/workspace/.config/rclone/rclone.conf
test -s "$RCLONE_CONFIG"
curl --fail --silent http://127.0.0.1:8000/health >/dev/null
bash backup.sh loop >> logs/backup-loop.log 2>&1 &
.client-venv/bin/python extract.py run --endpoints http://127.0.0.1:8000 \
  --limit 0 --concurrency "${EXTRACTION_CONCURRENCY:-8}" \
  --max-hours "$hours" --hourly-rate "${MAX_GPU_RATE_USD:-0.19}" "$@"
