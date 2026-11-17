#!/usr/bin/env bash
# Copy only immutable result parts plus atomically-written progress/manifest.
set -euo pipefail
cd /workspace/job-extraction
destination='gdrive:tech-extraction/runs/a116a630-qwen35-q8'
backup_once() {
  rclone copy output "$destination" --exclude '*.tmp' --exclude '.lock' \
    --exclude 'current.jsonl' --transfers 2 --checkers 4 --retries 3 \
    --log-level INFO --log-file logs/backup.log
}
if [[ ${1:-once} == loop ]]; then
  while true; do
    if backup_once; then
      date -u +%FT%TZ > logs/last-backup-success.txt
    else
      echo 'Drive copy failed; local results remain. Check logs/backup.log.' >&2
    fi
    sleep 120
  done
else
  backup_once
fi
