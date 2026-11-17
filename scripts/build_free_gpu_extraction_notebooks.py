"""Build self-contained Colab and Kaggle notebooks for disjoint extraction lanes."""

import ast
import base64
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLAN = ROOT / 'data/processed/extraction_planning'
SHARDS = json.loads((PLAN / 'high_score_075/runpod-buckets-01-47.jsonl.gz.manifest.json').read_text())
SOURCE_SHA = json.loads((PLAN / 'high_score_075/retained-high-075.jsonl.gz.manifest.json').read_text())['input_sha256']
PAYLOADS = {
    'extract.py': ROOT / 'backend/src/skillgap/market/extraction_gpu.py',
    'system-prompt.txt': PLAN / 'runpod-package-a40-high075/system-prompt.txt',
    'job-extraction.schema.json': PLAN / 'runpod-package-a40-high075/job-extraction.schema.json',
}


def cell(kind, source):
    if kind == 'code':
        ast.parse(source)
    return {'cell_type': kind, 'metadata': {}, 'source': source.splitlines(True),
            **({'execution_count': None, 'outputs': []} if kind == 'code' else {})}


def notebook(platform, first, last):
    count = sum(SHARDS['bucket_counts'][str(i)] for i in range(first, last + 1))
    label = f'{platform}-t4-high075-buckets-{first:02d}-{last:02d}-v1'
    input_name = f'high075-buckets-{first:02d}-{last:02d}.jsonl.gz'
    cells = []
    cells.append(cell('markdown', f'''# {platform.title()} T4 extraction: buckets {first:02d}–{last:02d}

This notebook runs **Qwen3.5-4B LLM inference** on {count:,} postings with classifier score at least 0.75. It uses the same schema and grounded extraction worker as the A40. These buckets do not overlap with Colab's existing bucket 00 or A40 buckets 01–47.

Run cells in order on a **T4 GPU**. The final worker cell runs for up to six hours, saving sealed parts about every two minutes. Rerun it to resume. The worker has no posting-count cap; a free GPU session may end before it finishes this lane. A failed response stays recorded as a failure and does not count as a valid extraction.

Results: `MyDrive/tech-extraction/runs/{label}/first-run/`. A copy of the selected input is saved to `MyDrive/tech-extraction/input/{input_name}` so later sessions do not rescan the 3.3 GB source.

The `0.001` hourly-rate argument is a required positive placeholder for free notebook runtimes; its printed rental estimate is **not** a cloud bill.
'''))
    if platform == 'colab':
        setup = f'''from google.colab import drive
drive.mount('/content/drive')
import os
from pathlib import Path
os.environ['CUDA_VISIBLE_DEVICES'] = '0'
import torch
assert torch.cuda.is_available() and 'T4' in torch.cuda.get_device_name(0), 'Select a T4 GPU runtime'
print('GPU:', torch.cuda.get_device_name(0))
WORK = Path('/content/tech-extraction-{first:02d}-{last:02d}')
WORK.mkdir(parents=True, exist_ok=True)
DRIVE_ROOT = Path('/content/drive/MyDrive/tech-extraction')
RUN_ROOT = DRIVE_ROOT / 'runs/{label}/first-run'
RUN_ROOT.mkdir(parents=True, exist_ok=True)
INPUT_CACHE = DRIVE_ROOT / 'input/{input_name}'
SOURCE = DRIVE_ROOT / 'input/retained.jsonl.gz'
assert SOURCE.exists() or INPUT_CACHE.exists(), 'Drive source and selected input are missing'
print('Results:', RUN_ROOT)
'''
    else:
        setup = f'''# In Kaggle: Settings → Accelerator → GPU T4 x2 (or T4), Internet → On.
# Create a private Kaggle Secret named RCLONE_CONFIG_BASE64 from your Mac's
# ~/.config/rclone/tech-extraction.conf. Never paste the value into this notebook.
import base64, os, shutil, socket, subprocess
from pathlib import Path
from kaggle_secrets import UserSecretsClient
os.environ['CUDA_VISIBLE_DEVICES'] = '0'
import torch
assert torch.cuda.is_available() and 'T4' in torch.cuda.get_device_name(0), 'Select a T4 GPU runtime'
print('GPU:', torch.cuda.get_device_name(0))
WORK = Path('/kaggle/temp/tech-extraction-{first:02d}-{last:02d}')
WORK.mkdir(parents=True, exist_ok=True)
try:
    with socket.create_connection(('pypi.org', 443), timeout=10):
        pass
except OSError as exc:
    raise RuntimeError('Kaggle has no outbound Internet. In the notebook Settings pane, set Session options → Internet to On, restart the session, and rerun this cell.') from exc
if shutil.which('rclone') is None:
    subprocess.run(['apt-get', 'update', '-qq'], check=True, stdout=subprocess.DEVNULL)
    subprocess.run(['apt-get', 'install', '-y', '-qq', 'rclone'], check=True, stdout=subprocess.DEVNULL)
config = Path('/tmp/tech-extraction-rclone.conf')
config.write_bytes(base64.b64decode(UserSecretsClient().get_secret('RCLONE_CONFIG_BASE64')))
config.chmod(0o600)
os.environ['RCLONE_CONFIG'] = str(config)
RUN_ROOT = 'gdrive:tech-extraction/runs/{label}/first-run'
INPUT_CACHE = 'gdrive:tech-extraction/input/{input_name}'
SOURCE = 'gdrive:tech-extraction/input/retained.jsonl.gz'
subprocess.run(['rclone', 'lsf', 'gdrive:tech-extraction/input/'], check=True)
print('Results:', RUN_ROOT)
'''
    cells.append(cell('code', setup))
    cells.append(cell('code', '''get_ipython().run_line_magic('pip', '-q install "vllm==0.32.0" "jsonschema==4.23.0"')
get_ipython().run_line_magic('pip', '-q uninstall -y torchcodec')
'''))
    encoded = {name: base64.b64encode(path.read_bytes()).decode() for name, path in PAYLOADS.items()}
    transfer = ('''if INPUT_CACHE.exists():
    temporary_input = input_path.with_suffix('.download')
    shutil.copyfile(INPUT_CACHE, temporary_input)
    temporary_input.replace(input_path)
else:
    assert SOURCE.exists(), 'Missing Drive source'
    assert shutil.disk_usage(WORK).free > SOURCE.stat().st_size + 2_000_000_000
    shutil.copyfile(SOURCE, source_path)
''' if platform == 'colab' else '''temporary_input = input_path.with_suffix('.download')
cached = subprocess.run(['rclone', 'copyto', INPUT_CACHE, str(temporary_input)],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0
if cached:
    temporary_input.replace(input_path)
else:
    temporary_input.unlink(missing_ok=True)
if not cached:
    assert shutil.disk_usage(WORK).free > 5_500_000_000, 'Not enough temporary disk for source archive'
    subprocess.run(['rclone', 'copyto', SOURCE, str(source_path)], check=True)
''')
    save_input = ('''shutil.copyfile(input_path, INPUT_CACHE)
''' if platform == 'colab' else '''subprocess.run(['rclone', 'copyto', str(input_path), INPUT_CACHE], check=True)
''')
    prep = f'''import base64, gzip, hashlib, importlib.metadata, json, shutil
from pathlib import Path

def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(8 * 1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()

input_path = WORK / '{input_name}'
source_path = WORK / 'retained-original.jsonl.gz'
expected_rows = {count}
if not input_path.exists():
{''.join('    '+line if line.strip() else line for line in transfer.splitlines(True)) if platform == 'colab' else ''.join('    '+line if line.strip() else line for line in transfer.splitlines(True))}
if not input_path.exists():
    assert sha256(source_path) == '{SOURCE_SHA}', 'Source archive checksum differs'
    temporary = input_path.with_suffix('.gz.tmp')
    selected = 0
    with gzip.open(source_path, 'rb') as src, temporary.open('wb') as raw:
        with gzip.GzipFile(filename='', fileobj=raw, mode='wb', mtime=0) as dst:
            for line in src:
                row = json.loads(line)
                if float(row['eligibility_score']) < 0.75:
                    continue
                bucket = int.from_bytes(hashlib.blake2b(row['posting_key'].encode(), digest_size=8).digest(), 'big') % 64
                if {first} <= bucket <= {last}:
                    dst.write(line)
                    selected += 1
    if selected != expected_rows:
        temporary.unlink(missing_ok=True)
        raise ValueError(f'Selected {{selected}} rows; expected {{expected_rows}}')
    temporary.replace(input_path)
{''.join('    '+line if line.strip() else line for line in save_input.splitlines(True))}source_path.unlink(missing_ok=True)
with gzip.open(input_path, 'rb') as stream:
    actual_rows = sum(1 for _ in stream)
assert actual_rows == expected_rows, (actual_rows, expected_rows)
package = WORK / 'package'
package.mkdir(exist_ok=True)
PAYLOADS = {json.dumps(encoded)}
for name, content in PAYLOADS.items():
    (WORK / name if name == 'extract.py' else package / name).write_bytes(base64.b64decode(content))
manifest = {{
    'input_rows': actual_rows, 'input_sha256': sha256(input_path), 'engine': 'vllm',
    'engine_revision': 'vllm-' + importlib.metadata.version('vllm'),
    'model': {{'repository': 'Qwen/Qwen3.5-4B',
              'revision': '851bf6e806efd8d0a36b00ddf55e13ccb7b8cd0a', 'dtype': 'float16'}},
}}
(package / 'package.json').write_text(json.dumps(manifest, indent=2) + '\\n')
print('Prepared', actual_rows, 'postings; SHA-256:', manifest['input_sha256'])
'''
    cells.append(cell('code', prep))
    serve = '''import json, subprocess, time, urllib.request

def server_ready():
    try:
        with urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=5) as response:
            if response.status != 200:
                return False
        with urllib.request.urlopen('http://127.0.0.1:8000/v1/models', timeout=5) as response:
            models = json.load(response)
        return any(model.get('id') == 'job-extractor' for model in models.get('data', []))
    except Exception:
        return False

if server_ready():
    print('Reusing healthy Qwen3.5-4B server')
else:
    existing = globals().get('server')
    if existing is None or existing.poll() is not None:
        log = (WORK / 'vllm.log').open('a')
        command = ['vllm', 'serve', 'Qwen/Qwen3.5-4B',
                   '--revision', '851bf6e806efd8d0a36b00ddf55e13ccb7b8cd0a',
                   '--served-model-name', 'job-extractor', '--host', '127.0.0.1', '--port', '8000',
                   '--dtype', 'float16', '--language-model-only', '--tensor-parallel-size', '1',
                   '--max-model-len', '8192', '--max-num-seqs', '2',
                   '--max-num-batched-tokens', '8192', '--gpu-memory-utilization', '0.88',
                   '--enable-prefix-caching']
        server = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT)
    deadline = time.monotonic() + 1800
    while time.monotonic() < deadline:
        if server.poll() is not None:
            raise RuntimeError('vLLM exited; inspect ' + str(WORK / 'vllm.log'))
        if server_ready():
            print('vLLM ready')
            break
        time.sleep(3)
    else:
        print((WORK / 'vllm.log').read_text()[-4000:])
        raise TimeoutError('vLLM did not become healthy within 30 minutes')
'''
    cells.append(cell('code', serve))
    if platform == 'colab':
        restore = '''remote_parts = RUN_ROOT / 'parts'
remote_parts.mkdir(parents=True, exist_ok=True)
for source in remote_parts.glob('*.jsonl.gz'):
    target = parts / source.name
    if not target.exists():
        shutil.copy2(source, target)
for name in ('run-manifest.json',):
    source = RUN_ROOT / name
    if source.exists() and not (output / name).exists():
        shutil.copy2(source, output / name)
'''
        backup = '''for source in parts.glob('*.jsonl.gz'):
    target = remote_parts / source.name
    if not target.exists():
        shutil.copy2(source, target)
for name in ('progress.json', 'run-manifest.json'):
    source = output / name
    if source.exists():
        shutil.copy2(source, RUN_ROOT / name)
'''
    else:
        restore = '''subprocess.run(['rclone', 'copy', RUN_ROOT, str(output),
                '--exclude', 'current.jsonl', '--exclude', '*.tmp'], check=False)
'''
        backup = '''subprocess.run(['rclone', 'copy', str(output), RUN_ROOT,
                '--exclude', 'current.jsonl', '--exclude', '.lock', '--exclude', '*.tmp',
                '--transfers', '2', '--checkers', '4'], check=True, timeout=600)
'''
    worker = f'''import json, shutil, subprocess, sys, threading
output = WORK / 'output'
output.mkdir(exist_ok=True)
parts = output / 'parts'
parts.mkdir(exist_ok=True)
{restore}
backup_lock = threading.Lock()
def backup_once():
    with backup_lock:
{''.join('        '+line if line.strip() else line for line in backup.splitlines(True))}
stop_backup = threading.Event()
def backup_loop():
    while not stop_backup.wait(120):
        try:
            backup_once()
        except Exception as exc:
            print('Backup error:', exc)
backup_thread = threading.Thread(target=backup_loop, daemon=True)
backup_thread.start()
cmd = [sys.executable, str(WORK / 'extract.py'), 'run',
       '--input', str(input_path), '--package', str(package), '--output', str(output),
       '--endpoints', 'http://127.0.0.1:8000', '--concurrency', '2',
       '--max-hours', '6', '--hourly-rate', '0.001', '--limit', '0']
try:
    result = subprocess.run(cmd, check=False)
finally:
    stop_backup.set()
    backup_thread.join(timeout=620)
    backup_once()
print('Worker exit code:', result.returncode)
print(json.loads((output / 'progress.json').read_text()))
print('Saved results:', RUN_ROOT)
'''
    cells.append(cell('code', worker))
    cells.append(cell('code', '''# Inspect a few valid outputs without loading every part into memory.
import gzip, json
print(json.loads((output / 'progress.json').read_text()))
shown = 0
for part in sorted(parts.glob('*.jsonl.gz')):
    with gzip.open(part, 'rt') as stream:
        for line in stream:
            row = json.loads(line)
            if row['status'] == 'ok':
                print(json.dumps({'title': row['source'].get('title'), 'extraction': row['extraction']}, ensure_ascii=False))
                shown += 1
                if shown == 3:
                    break
    if shown == 3:
        break
'''))
    return {'nbformat': 4, 'nbformat_minor': 5,
            'metadata': {'kernelspec': {'name': 'python3', 'display_name': 'Python 3'},
                         'language_info': {'name': 'python'}}, 'cells': cells}


def main():
    for platform, first, last in [('colab', 48, 55), ('kaggle', 56, 63)]:
        path = ROOT / f'notebooks/tech_extraction_{platform}_high075_{first:02d}_{last:02d}.ipynb'
        path.write_text(json.dumps(notebook(platform, first, last), indent=1, ensure_ascii=False) + '\n')
        print(path)


if __name__ == '__main__':
    main()
