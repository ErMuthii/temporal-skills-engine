#!/usr/bin/env bash
set -euo pipefail
cd /workspace/job-extraction
export RCLONE_CONFIG=/workspace/.config/rclone/rclone.conf
destination="gdrive:tech-extraction/runs/${EXTRACTION_RUN_NAME:-a116a630-qwen35-vllm-${GPU_NAME:-A4500}}"
backup_once() {
  test -s "$RCLONE_CONFIG"
  rclone copy output "$destination/first-run" --exclude '*.tmp' --exclude '.lock' \
    --exclude current.jsonl --transfers 2 --checkers 4 --retries 3 \
    --log-level INFO --log-file logs/backup.log
  if [[ -d output-stratified ]]; then
    rclone copy output-stratified "$destination/stratified" \
      --exclude '*.tmp' --exclude '.lock' --exclude current.jsonl \
      --transfers 2 --checkers 4 --retries 3 \
      --log-level INFO --log-file logs/backup.log
  fi
  if [[ -f sample-package/sampling-manifest.json ]]; then
    rclone copyto sample-package/sampling-manifest.json \
      "$destination/stratified/sampling-manifest.json" \
      --log-level INFO --log-file logs/backup.log
  fi
}
if [[ ${1:-once} == loop ]]; then
  while true; do
    if backup_once; then
      date -u +%FT%TZ > logs/last-backup-success.txt
    else
      echo 'Backup failed; check Drive access/quota. Local parts remain intact.' >&2
    fi
    sleep 120
  done
else
  backup_once
fi
