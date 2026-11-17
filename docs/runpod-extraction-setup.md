# Runpod RTX A5000 extraction launch

Prepared 31 October 2026. This package has not rented a Pod. Capacity and actual
GPU performance are not confirmed. It processes the 2,153,695 retained postings;
it does not train the model. Completion of the entire archive within $20 is not promised.

## Final configuration

| Setting | Value |
|---|---|
| Cloud / GPU | Secure, one NVIDIA RTX A5000 (24 GB) |
| Quoted GPU rate / accepted maximum | $0.27/hour / $0.30/hour |
| Host CUDA minimum | 12.9; do not silently lower it |
| Container | vLLM 0.32.0 CUDA 12.9, pinned Linux AMD64 digest in generated JSON |
| Model | Qwen/Qwen3.5-4B, pinned revision, BF16, text only, thinking disabled |
| Model process | One server; eight concurrent requests |
| Context / output ceiling | 8,192 / 2,048 tokens |
| Storage | 30 GB container; 60 GB persistent at /workspace |
| Access | SSH TCP 22; model localhost:8000 only |
| Stop | After full-run exit, service failure, 72 hours from bootstrap, or 2 hours without input |

Estimated running total is $0.2825/hour, or $20.34 over 72 hours, using
$0.10/GB/month storage and a 720-hour month. Shutdown draining/backups can add
up to about 30 minutes. The $12 running-spend target is an estimate, not a provider
billing cap. Image-pull time before bootstrap, taxes, and other account spending
are outside this watchdog. The stopped 60 GB volume costs approximately $0.40/day
at $0.20/GB/month. Stop preserves data; terminate deletes it.
With the $12 target and $0.2825/hour estimated rate, the effective running
window is approximately 42.5 hours, earlier than the 72-hour outer limit.

References: [Runpod creation API](https://docs.runpod.io/api-reference-v2/pods/create-a-pod),
[stop API](https://docs.runpod.io/api-reference-v2/pods/trigger-a-pod-state-transition),
[Secrets](https://docs.runpod.io/pods/templates/secrets),
[storage pricing](https://docs.runpod.io/pods/pricing).

## 1. Prepare on your Mac before renting

Create a Runpod API key that can read and stop your Pod. In Runpod Secrets,
create a secret named **job_stop_api_key**, with that key as its value.
The launch JSON references the secret; it never contains its value.
The launch helper separately asks for a key with permission to create Pods.
Do not paste either key into chat.

```bash
cd '/Users/EricMuthii/Desktop/Final Year Project Workfile/temporal-analysis-engine'
python3 scripts/build_runpod_extraction_package.py --gpu a5000
python3 scripts/launch_runpod_extraction.py --gpu a5000
```

The builder uses your existing `~/.ssh/id_ed25519.pub`. To choose another public
key, pass `--ssh-public-key /absolute/path/to/key.pub`, then use its matching
private key in the SSH commands below. The preview command does not rent anything.

If you already configured the dedicated Drive remote, reuse it. Otherwise:

```bash
brew install rclone
mkdir -p "$HOME/.config/rclone"
rclone --config "$HOME/.config/rclone/tech-extraction.conf" config
```

Choose new remote, name `gdrive`, storage Google Drive, blank client ID/secret,
scope `drive.file`, blank service-account file, and browser authentication.
This remote can access files created through it. Upload the input using that same
configuration; an existing Drive upload made through a different app may be invisible.
If you previously authorized `drive.readonly`, changing `scope` in the config does
not upgrade the existing OAuth token. Run
`rclone --config "$HOME/.config/rclone/tech-extraction.conf" config reconnect gdrive:`
and approve the new Google browser consent before uploading.

```bash
chmod 600 "$HOME/.config/rclone/tech-extraction.conf"
rclone --config "$HOME/.config/rclone/tech-extraction.conf" copyto \
  data/processed/eligibility_filter/archive/a116a63056f4530e74a01da1/retained.jsonl.gz \
  gdrive:tech-extraction/input/retained.jsonl.gz --progress
```

## 2. Launch (starts billing)

```bash
python3 scripts/launch_runpod_extraction.py --gpu a5000 --create
```

This sends the generated `data/processed/extraction_planning/runpod-a5000.json`
to the current Runpod v2 API. It overrides the image entrypoint so SSH and the
watchdog actually start. Do not paste the startup command into a plain vLLM
template's CMD field: that would keep its incompatible default entrypoint.
If capacity is unavailable, leave the CUDA requirement intact. If a request
times out, check the console before retrying to avoid duplicate paid Pods.

The price guard runs at startup, after allocation. Verify the console's displayed
GPU rate is at most $0.30/hour. If it exceeds that, stop the Pod and revise the budget before proceeding.
Watch startup logs for `watchdog: armed`; missing secret/permissions can prevent
automatic stopping, in which case use the console Stop button immediately.

## 3. Connect the terminal and Drive

In the Pod's Connect panel, copy the host and port from **SSH over exposed TCP**.
Set the following to those actual values on your Mac:

```bash
read 'RUNPOD_HOST?Runpod SSH host: '
read 'RUNPOD_PORT?Runpod SSH port: '
ssh -i "$HOME/.ssh/id_ed25519" -p "$RUNPOD_PORT" "root@$RUNPOD_HOST" \
  'mkdir -p /workspace/.config/rclone; chmod 700 /workspace/.config/rclone'
scp -i "$HOME/.ssh/id_ed25519" -P "$RUNPOD_PORT" \
  "$HOME/.config/rclone/tech-extraction.conf" \
  "root@$RUNPOD_HOST:/workspace/.config/rclone/rclone.conf"
ssh -i "$HOME/.ssh/id_ed25519" -p "$RUNPOD_PORT" "root@$RUNPOD_HOST"
```

Accept the host key only for the Pod connection you selected. The following
commands run **inside the Pod terminal**:

```bash
cd /workspace/job-extraction
export RCLONE_CONFIG=/workspace/.config/rclone/rclone.conf
chmod 600 "$RCLONE_CONFIG"
rclone copyto gdrive:tech-extraction/input/retained.jsonl.gz \
  input/retained.jsonl.gz --progress
(cd input && sha256sum -c ../input.sha256)
tail -n 30 logs/vllm.log
curl --fail http://127.0.0.1:8000/health && echo 'Model ready'
```

The image automatically downloads the pinned model into `/workspace/cache`.
If health is not ready, inspect the model log and rerun the health command once
loading completes. SSH starts before model loading. No public model API is exposed.

## 4. Start extraction

First process up to 1,000 postings to obtain real speed and output-size figures:

```bash
tmux new-session -d -s first-run \
  'cd /workspace/job-extraction && .client-venv/bin/python extract.py run --endpoints http://127.0.0.1:8000 --limit 1000 --concurrency 8 --max-hours 1 --hourly-rate 0.30 > logs/first-run.log 2>&1'
tail -f logs/first-run.log
```

Ctrl-C exits `tail`, leaving the worker running. Once the first worker exits,
continue with all remaining postings:

```bash
tmux new-session -d -s extraction \
  'cd /workspace/job-extraction && bash full_run.sh > logs/full-run.log 2>&1'
tail -f logs/full-run.log
```

The full run resumes completed work, starts Drive backups every two minutes,
and requests a Pod stop when it exits. Do not start both workers together.
Check `logs/backup.log` and `logs/last-backup-success.txt` for Drive progress.
Results are immutable compressed JSONL parts under `output`, copied to
`gdrive:tech-extraction/runs/a116a630-qwen35-vllm-A5000`.

The 72-hour deadline includes setup and the first run and survives restarts;
restarting does not buy another 72-hour window. It begins when bootstrap runs,
not when the full worker starts. A first-run failure still needs attention; the
first-run command alone does not stop the Pod immediately, but the watchdog remains active.

Overlong postings and incomplete outputs are recorded separately, not silently
truncated or counted as successful. Eight concurrent requests share one loaded
model; there is no need to split the input or load two models on this GPU.

## 5. Stop and retrieve results

For an early controlled stop, inside the Pod:

```bash
cd /workspace/job-extraction
python3 control.py stop
```

This stops new work, drains current requests, attempts the final backup, and calls
Runpod's stop action. **Confirm the Pod is Stopped/EXITED in the console.** If the
API or network fails, use the console Stop button. Automatic stopping is best-effort;
it is not an account spending limit. Never terminate while local-only results remain.

On your Mac, retrieve completed parts and merge successful records:

```bash
cd '/Users/EricMuthii/Desktop/Final Year Project Workfile/temporal-analysis-engine'
rclone --config "$HOME/.config/rclone/tech-extraction.conf" copy \
  gdrive:tech-extraction/runs/a116a630-qwen35-vllm-A5000 \
  data/processed/extraction_planning/runpod-results --progress
uv run --project backend python -m skillgap.market.extraction_gpu merge \
  --output data/processed/extraction_planning/runpod-results \
  --destination data/processed/extraction_planning/runpod-successes.jsonl.gz
```

Keep the downloaded parts and manifests for provenance. Delete the stopped Pod
only after recovering any results whose final backup failed. The generated
package contains no input archive, model weights, private SSH key, or API key.
