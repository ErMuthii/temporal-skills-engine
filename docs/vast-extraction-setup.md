# Vast A5000 extraction: complete setup

Prepared for machine 26534's two RTX A5000 GPUs and advertised CUDA 12.5 limit.
Nothing in this guide has rented a GPU, accessed Drive, or started paid inference.
GPU compilation and actual model throughput still require the rented host.

## Important change from the earlier outline

Use **llama.cpp compiled with CUDA 12.4**, not the earlier unpinned vLLM install.
The host's driver supports that older toolkit; we compile native A5000 (`sm_86`)
kernels rather than assume CUDA forward-compatibility support. A container cannot
upgrade the host driver. This route supports concurrent requests and schema-guided
JSON, but no earlier hypothetical vLLM speed should be treated as its measured speed.

The model is **Unsloth's Q8_0 GGUF conversion of Qwen3.5-4B**, about 4.48GB, not
the BF16 model from the original outline. Model repository revision, file SHA256,
llama.cpp revision, prompt/schema and input hashes are pinned in package.json.
One full copy runs on each GPU. Reasoning is disabled. Initial settings are eight
concurrent requests per GPU and 8,192 context tokens per slot (input + output).

Source documentation: [llama.cpp build](https://github.com/ggml-org/llama.cpp/blob/master/docs/build.md),
[server](https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md),
[model conversion](https://huggingface.co/unsloth/Qwen3.5-4B-GGUF),
[Vast CLI](https://docs.vast.ai/cli/hello-world),
[rclone Drive](https://rclone.org/drive/),
[rclone remote setup](https://rclone.org/remote_setup/).

## 1. On your Mac, before renting

Run these commands in Mac Terminal. Homebrew is assumed installed. The package has
already been built; the build command below recreates it after any code changes.

```bash
cd '/Users/EricMuthii/Desktop/Final Year Project Workfile/temporal-analysis-engine'
python3 scripts/build_vast_extraction_package.py
brew install rclone
mkdir -p "$HOME/.config/rclone"
chmod 700 "$HOME/.config/rclone"
rclone --config "$HOME/.config/rclone/tech-extraction.conf" config
```

In the interactive rclone menu:

1. `n` for a new remote; name it **gdrive**.
2. Storage: choose **drive** / Google Drive (numbers vary by rclone version).
3. Client ID and secret: leave blank to use rclone's client.
4. Scope: choose **drive.file**, access to files created by this application.
   This fresh workflow creates its own input/output folders. It does not need your
   pre-existing Drive archive or full access to your Drive.
5. Service-account file: leave blank. Advanced configuration: `n`.
6. Browser authentication: `y`; sign into your Google account and allow access.
7. Shared/team Drive: `n` for a personal My Drive folder.
8. Keep the remote: `y`; quit: `q`.

If your version asks different questions, select the equivalent choices. Never
paste the resulting OAuth token into this chat, a notebook, or a public repository.

```bash
chmod 600 "$HOME/.config/rclone/tech-extraction.conf"
rclone --config "$HOME/.config/rclone/tech-extraction.conf" mkdir gdrive:tech-extraction/input
rclone --config "$HOME/.config/rclone/tech-extraction.conf" mkdir gdrive:tech-extraction/setup

rclone --config "$HOME/.config/rclone/tech-extraction.conf" copyto \
  data/processed/eligibility_filter/archive/a116a63056f4530e74a01da1/retained.jsonl.gz \
  gdrive:tech-extraction/input/retained.jsonl.gz --progress --checksum

rclone --config "$HOME/.config/rclone/tech-extraction.conf" copyto \
  data/processed/extraction_planning/vast-extraction-package.tar.gz \
  gdrive:tech-extraction/setup/vast-extraction-package.tar.gz --progress --checksum

rclone --config "$HOME/.config/rclone/tech-extraction.conf" lsl gdrive:tech-extraction/input
```

Finish this upload **before renting**. Keep the compressed input intact. Ensure
Drive has room for the 3.5GB input plus several GB of outputs. Output size is not
known in advance. This creates files in Drive, not a public share link.

Prepare a dedicated SSH key (do not overwrite an existing one):

```bash
mkdir -p "$HOME/.ssh"
chmod 700 "$HOME/.ssh"
if [ ! -f "$HOME/.ssh/vast_extraction" ]; then
  ssh-keygen -t ed25519 -f "$HOME/.ssh/vast_extraction" -C 'vast-extraction'
fi
pbcopy < "$HOME/.ssh/vast_extraction.pub"
```

Paste that **public key** into Vast's SSH Keys page. Keep `vast_extraction`, the
private file without `.pub`, on your Mac.

## 2. Rent through the Vast website

Select the first Australian offer, **machine 26534**, if still available:

- On-Demand, 2 x RTX A5000, 24GB each.
- Custom Docker image: **`nvidia/cuda:12.4.1-devel-ubuntu22.04`**.
- Launch mode: **SSH**, with direct SSH where available.
- Container disk: **80GB**; no separate persistent volume needed.
- Do not select a CUDA 13 image or a CUDA runtime-only image: compiling requires
  the **devel** image with `nvcc`.
- Review the final hourly rate and inbound/outbound bandwidth charges. Disk
  allocation may change the displayed rate. Add only the credit you intend to use.

If this image is rejected by the offer/template system, stop at this point; do not
substitute an arbitrary newer CUDA image. A CUDA-12.4 development image with SSH
is the dependency for setup.sh.

After creating it, save the **instance ID** from Instances. This is **not** machine
ID 26534, host ID 78669, or the offer/type ID. Open Connect and note its SSH host
and external port. Only the SSH port needs public access; model ports stay local.

## 3. Mac: connect and transfer the small setup package

Replace the two values below with the host and port shown in Vast's SSH command.
The commands assume Vast's normal root user. If Connect specifies another user,
use that exact user instead and adapt the root-owned paths in this guide.

```bash
export VAST_HOST='REPLACE_WITH_SSH_HOST'
export VAST_PORT='REPLACE_WITH_SSH_PORT'

ssh -i "$HOME/.ssh/vast_extraction" -p "$VAST_PORT" "root@$VAST_HOST" \
  'mkdir -p /workspace/job-extraction /root/.config/rclone; chmod 700 /root/.config/rclone'

scp -i "$HOME/.ssh/vast_extraction" -P "$VAST_PORT" \
  "$HOME/.config/rclone/tech-extraction.conf" \
  "root@$VAST_HOST:/root/.config/rclone/rclone.conf"

scp -i "$HOME/.ssh/vast_extraction" -P "$VAST_PORT" \
  '/Users/EricMuthii/Desktop/Final Year Project Workfile/temporal-analysis-engine/data/processed/extraction_planning/vast-extraction-package.tar.gz' \
  "root@$VAST_HOST:/workspace/job-extraction/package.tar.gz"

ssh -i "$HOME/.ssh/vast_extraction" -p "$VAST_PORT" "root@$VAST_HOST"
```

Accept the SSH host key only for the host shown in your instance's Connect details.
Copying the dedicated rclone config authenticates this server to the same
app-created files in Drive. Do not copy your entire project `.env` or other keys.

## 4. Vast terminal: install and download the pinned model

All commands from here through step 11 run **inside the Vast SSH session**.

```bash
cd /workspace/job-extraction
tar -xzf package.tar.gz
chmod 600 /root/.config/rclone/rclone.conf
nvidia-smi
df -h /workspace
nvcc --version
set -o pipefail
bash setup.sh 2>&1 | tee setup.log
```

Confirm setup ends with **Setup complete** and shows two CUDA GPUs. If any build
or model-hash step fails, do not continue. The build targets the A5000 architecture
and uses eight compile jobs. Keep the setup log if diagnosing an error.

Use rclone to fetch the existing archive and compare its known checksum:

```bash
rclone listremotes
rclone copyto gdrive:tech-extraction/input/retained.jsonl.gz \
  input/retained.jsonl.gz --progress --checksum
(cd input && sha256sum -c ../input.sha256)
rclone mkdir gdrive:tech-extraction/runs/a116a630-qwen35-q8
rclone lsd gdrive:tech-extraction
```

The checksum must report **OK**. No `drive.mount()` is used on Vast. We use file
copies so inference reads local SSD rather than repeatedly reading through Drive.

## 5. Configure automatic instance stopping

Create a Vast API key in your account's Keys page. Restrict it to reading/stopping
this instance if the permissions interface permits. This is for billing control;
the model itself needs no Groq or other paid inference API key.

The following prompts securely for that key. Enter the **rented instance ID**.

```bash
python3 - <<'PY'
import getpass, json, os
from pathlib import Path
instance_id = int(input('Vast INSTANCE ID (not machine/host ID): '))
key = getpass.getpass('Vast API key (hidden): ').strip()
if not key:
    raise SystemExit('Empty key; nothing saved')
folder = Path('/root/.config/job-extraction')
folder.mkdir(parents=True, exist_ok=True)
folder.chmod(0o700)
path = folder / 'vast.json'
fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
with os.fdopen(fd, 'w') as f:
    json.dump({'instance_id': instance_id, 'api_key': key}, f)
path.chmod(0o600)
print('Saved private stop configuration. Confirm the ID against the Vast console.')
PY
```

No stop request happens yet. The full-run wrapper will attempt to stop that
instance after completion, its time limit, or an extraction error. It never
destroys the disk. This is a best-effort API action, **not a guaranteed dollar
cap**; check the Vast console when it finishes. A killed process, network failure,
bad key, wrong instance ID or permission error can prevent stopping.

## 6. Launch both GPU model servers and Drive backups

```bash
cd /workspace/job-extraction
tmux new-session -d -s gpu0 'cd /workspace/job-extraction && bash serve.sh 0'
tmux new-session -d -s gpu1 'cd /workspace/job-extraction && bash serve.sh 1'

tail -n 20 logs/gpu-0.log
tail -n 20 logs/gpu-1.log
```

Give the models time to load, then:

```bash
curl --fail http://127.0.0.1:8000/health
curl --fail http://127.0.0.1:8001/health
nvidia-smi
```

Both health calls must report `status: ok`. Both GPUs should have a model process
and allocated memory. Look in both logs for layer offloading to CUDA; do not run
the archive if either process is CPU-only or has failed to allocate memory.

```bash
tmux new-session -d -s backup 'cd /workspace/job-extraction && bash backup.sh loop'
```

Backups copy sealed parts every two minutes. Local responses are journaled and
fsynced individually. If the whole host disappears, anything not yet copied to
Drive may need reprocessing; no script can recover unsaved host-local data.

## 7. Extract the first 1,000 actual postings

This produces usable results which the full run will reuse, and reports a real
completion speed rather than assuming an A5000 throughput figure.

```bash
tmux new-session -d -s first1000 \
  'cd /workspace/job-extraction && .venv/bin/python extract.py run --limit 1000 --max-hours 1 > logs/first1000.log 2>&1'

tail -f logs/first1000.log
```

Ctrl-C exits `tail`; it does not stop the extraction session. The first-1,000
command does **not** stop the instance automatically. Stay present for this step.

```bash
cat output/progress.json
tmux list-sessions
```

When `first1000` has finished, use `successful_postings_per_second` (combined
across both GPUs) to read the projected hours. Earlier messages' 5 or 10 jobs/s
were hypothetical, not a promise. If the runner stops after a high failure rate,
inspect the latest result part and GPU logs before proceeding.

## 8. Start the bounded full run

First confirm the `first1000` session has ended. The runner prevents two writers
from using the same output directory.

```bash
tmux new-session -d -s extract \
  'cd /workspace/job-extraction && RUN_HOURS=36 HOURLY_RATE=0.378 bash full_run.sh > logs/extract.log 2>&1'

tail -f logs/extract.log
```

Replace `HOURLY_RATE=0.378` if the final offer rate differs. At that rate, 36 hours
is $13.61 before setup, the first session, storage and bandwidth. It is a cautious
initial spending window, not a claim that all 2.15 million jobs finish in it.
The deadline stops new requests; existing requests may take several additional
minutes to finish, then the backup has a ten-minute deadline. Watch account spend.

On normal completion/time limit/error, full_run.sh copies sealed results, then
calls the Vast API to stop the instance. If the backup fails it still attempts
the stop, preserving the local disk for later recovery.

Monitor from a second SSH terminal:

```bash
cd /workspace/job-extraction
watch -n 5 nvidia-smi
```

Or inspect:

```bash
cat output/progress.json
cat logs/last-backup-success.txt
tail -n 30 logs/backup.log
```

The run streams the gzip, with only a bounded number of requests in flight. It
does not make two full input copies. Posting keys, source hashes, dates and
conflict flags are kept with results. Failures are not relabeled as nontech.

## 9. Pause, resume or recover on another instance

To stop dispatching new requests gracefully during the full run:

```bash
touch /workspace/job-extraction/STOP
```

The runner finishes in-flight requests and seals output; full_run.sh then backs
up and requests an instance stop. Do not destroy the instance at this stage.

To resume on the same disk: start the instance in Vast, reconnect, remove STOP,
restart the GPU/backup sessions from step 6 if they are absent, then repeat step 8.
Do not start duplicate tmux sessions. Python rebuilds its resume index from output
parts and its current journal and skips successful/previously attempted rows.

```bash
cd /workspace/job-extraction
rm -f STOP
```

On a replacement host, repeat setup and input download, then restore completed
results **before** starting extraction:

```bash
rclone copy gdrive:tech-extraction/runs/a116a630-qwen35-q8 output \
  --progress --checksum
```

Keep the same package, input, model and prompt. A changed signature requires a
different output directory and Drive run name. Never run two machines writing
the same output/run path; this package is for the selected single two-GPU host.

## 10. Handle deferred and incomplete results explicitly

`progress.json` distinguishes successful output from failures, overlong inputs
and responses that hit the output limit. A finished scan is not necessarily a
finished extraction. The main run does not truncate job descriptions.

To retry unsuccessful records with more context, once the first run is stopped
and you have chosen to spend more time: restart the instance as needed, remove
STOP, stop the two old model sessions if present and start four larger slots per GPU:

```bash
cd /workspace/job-extraction
rm -f STOP
tmux kill-session -t gpu0 2>/dev/null || true
tmux kill-session -t gpu1 2>/dev/null || true
tmux new-session -d -s gpu0 \
  'cd /workspace/job-extraction && SLOTS=4 TOTAL_CONTEXT=131072 bash serve.sh 0'
tmux new-session -d -s gpu1 \
  'cd /workspace/job-extraction && SLOTS=4 TOTAL_CONTEXT=131072 bash serve.sh 1'
```

After both health endpoints return OK, restart backups if needed, then:

```bash
tmux new-session -d -s retry \
  'cd /workspace/job-extraction && RUN_HOURS=2 bash full_run.sh --retry-failures --concurrency 4 --max-tokens 4096 > logs/retry.log 2>&1'
```

This may also process previously unattempted rows if the main scan was incomplete.
If larger context cannot fit GPU memory, lower parallel slots and client
concurrency together. Any descriptions still too long remain explicitly deferred;
this package does not implement chunk-and-merge for arbitrarily long postings.

## 11. Final export and backup

Do this while the instance is running and no extraction writer is active. If it
already auto-stopped, you can instead download sealed parts on your Mac and run
the merge command there with the same Python dependencies, if disk space permits.
You do not need a merged file to preserve or use the immutable result parts.

```bash
cd /workspace/job-extraction
.venv/bin/python extract.py merge --destination output/successes.jsonl.gz
bash backup.sh once
rclone check output gdrive:tech-extraction/runs/a116a630-qwen35-q8 \
  --one-way --exclude '*.tmp' --exclude '.lock' --exclude current.jsonl
```

The merge refuses to overwrite an existing export. If you later add results,
choose a new filename such as `successes-v2.jsonl.gz`. It emits one success per
posting/text key and excludes failures. Preserve all parts and run-manifest for
provenance. Check counts before calling the extraction complete.

To stop manually after copying:

```bash
python3 stop_instance.py
```

Confirm **Stopped** in Vast. Once all files are safely in Drive, use **Destroy**
in Vast to end container-storage charges. Destroy deletes the instance's files;
stopping alone retains them and continues storage billing. Delete/revoke the
dedicated stop key when no longer needed. Keep your Drive source and outputs.

## Troubleshooting

- `nvcc` missing or wrong version: wrong container. The setup requires the named
  CUDA-12.4 **devel** image; do not attempt to replace the provider's host driver.
- Build failure: save setup.log and stop the instance while resolving it.
- Out of memory: use `SLOTS=4 TOTAL_CONTEXT=32768` and `--concurrency 4` initially.
- Drive permission error: check the dedicated config was copied and the input
  folder was created/uploaded using that same rclone config. Do not grant broader
  permissions automatically. Restore the same authorization flow if expired.
- No recent backup timestamp: inspect logs/backup.log, Drive quota and access.
- Failure rate exceeds 50% of the most recent 50 records: the runner stops
  dispatching to avoid wasting compute. It retains errors for diagnosis.
- Long source scans on resume: gzip is streamed from the beginning to find pending
  rows; completed requests are skipped. It does not re-run the model on them.
- Auto-stop failed: stop manually in the Vast console immediately. Closing SSH,
  closing tmux or killing Python does not itself stop GPU billing.
