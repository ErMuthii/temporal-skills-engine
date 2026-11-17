# A40 extraction lane: high-score cohort

This lane uses the existing 433,215-row `eligibility_score >= 0.75` archive.
`scripts/prepare_a40_high075.py` assigns hash buckets 01–47 to the A40: 317,778
postings. Bucket 00 belongs to the existing Colab notebook; 48–55 are assigned
to the new Colab notebook and 56–63 to Kaggle. Assignment is deterministic by posting key and recorded with
the source and output SHA-256 digests in the generated manifest. Assigned does
not mean completed: the Pod stops at its budget deadline, leaving unfinished
postings for a later worker. Never count a failed/nontech response as an
unprocessed posting or an extracted skill.

## Prepared files

- Local input: `data/processed/extraction_planning/high_score_075/runpod-buckets-01-47.jsonl.gz`
- Runpod request: `data/processed/extraction_planning/runpod-a40-high075.json`
- Runtime package: `data/processed/extraction_planning/runpod-extraction-package-a40-high075.tar.gz`
- Drive input: `gdrive:tech-extraction/input/retained.jsonl.gz` (already uploaded)
- Drive results: `gdrive:tech-extraction/runs/high075-buckets-01-47-qwen35-a40-v1/first-run/`

The request uses one Secure Cloud A40, pinned Qwen3.5-4B/vLLM, 30 GB container
disk, 60 GB persistent Pod volume, SSH only, and a `$9` estimated running spend
target. At the catalog GPU price of `$0.59/hour`, the configured total-rate
guard is `$0.62/hour` and the running window is about 15 hours after bootstrap.
Runpod bills for startup, storage, and stopped Pod volume; the watchdog is an
estimate and its stop call must be checked in the console. The Pod's persistent
volume survives a stop but is erased if the Pod is terminated.

## Mac preparation

```bash
cd '/Users/EricMuthii/Desktop/Final Year Project Workfile/temporal-analysis-engine'
python3 scripts/build_runpod_extraction_package.py --gpu a40 --high075-a40
```

The Runpod account secret `job_stop_api_key` must exist. The Pod reads it at
startup for its cost watchdog and stop requests. Launch by the Runpod MCP or:

```bash
python3 scripts/launch_runpod_extraction.py --gpu a40 --high075-a40 --create
```

Do not launch twice if creation times out; check the Runpod console first.
The Pod's bootstrap starts SSH and the private vLLM server. The runtime files
must be on `/workspace` before entering the Pod, which the generated request
does automatically. Copy the existing rclone configuration to the Pod over
the *direct TCP SSH* address shown in its Connect panel, or authorize its
`gdrive` remote in the Pod's web terminal. Do not paste tokens into chat.

## Pod terminal

```bash
cd /workspace/job-extraction
export RCLONE_CONFIG=/workspace/.config/rclone/rclone.conf
rclone copyto gdrive:tech-extraction/input/retained.jsonl.gz \
  input/retained-original.jsonl.gz --progress
python3 prepare_input.py
(cd input && sha256sum -c ../input.sha256)
curl --fail http://127.0.0.1:8000/health
tmux new-session -d -s extraction \
  'cd /workspace/job-extraction && bash full_run.sh > logs/full-run.log 2>&1'
tail -f logs/full-run.log
```

`prepare_input.py` selects the A40 buckets from the already uploaded archive,
checks their count and content against the Mac manifest, and records the Pod's
actual compressed-file hash. Keep the original archive until that check passes.

The worker skips successes in the same output folder when restarted. Every
result has a posting-content identity. Parts are sealed at 1,000 records or
two minutes; `backup.sh` copies sealed parts to Drive every two minutes and
the stop path performs one last backup. Check `logs/backup.log` and
`logs/last-backup-success.txt` before deleting the Pod. `output/progress.json`
reports successful postings, remaining assignments, tokens and speed.

To stop early without discarding results:

```bash
cd /workspace/job-extraction
python3 control.py stop
```

Confirm that the Pod is stopped in Runpod. If the automatic stop request fails,
use the console's Stop action. The saved results and posting identities allow
later workers to skip completed postings even if their prompt or provider differs.
