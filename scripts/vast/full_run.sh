#!/usr/bin/env bash
# A bounded run followed by backup and an API request to stop GPU billing.
set -euo pipefail
cd /workspace/job-extraction
test -s /root/.config/job-extraction/vast.json
mkdir -p logs
finish() {
  status=$?
  trap - EXIT
  echo 'Extraction stopped. Copying sealed results before stopping the instance.'
  timeout 600 bash backup.sh once || echo 'Backup incomplete; data remains on instance disk.'
  python3 stop_instance.py || echo 'MANUAL ACTION: STOP INSTANCE IN VAST CONSOLE'
  exit "$status"
}
trap finish EXIT
# Defaults to 36 hours to reserve setup, transfer and storage budget. This is
# elapsed time from launching this script, NOT a provider-enforced dollar cap.
.venv/bin/python extract.py run --limit 0 --max-hours "${RUN_HOURS:-36}" \
  --hourly-rate "${HOURLY_RATE:-0.378}" "$@"
