"""Generate a credential-free Runpod request; this never rents a Pod."""
import argparse
import base64
import json
import shutil
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
IMAGE = "vllm/vllm-openai@sha256:be7326dd2f0731b3c49bd7c09975b46323733dcac74757aa5d5ada60acdee217"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ssh-public-key', type=Path, default=Path.home() / '.ssh/id_ed25519.pub')
    parser.add_argument('--gpu', choices=['a4500', 'a4500secure', 'a5000', '4000ada', 'a40', 'a6000'], default='a4500')
    parser.add_argument('--high075-a40', action='store_true',
                        help='Use the disjoint high-score A40 input and a $9 compute budget')
    args = parser.parse_args()
    if args.high075_a40 and args.gpu != 'a40':
        parser.error('--high075-a40 requires --gpu a40')
    gpu_id, gpu_name, gpu_rate, cloud = {
        'a4500': ('NVIDIA RTX A4500', 'A4500', '0.19', 'COMMUNITY'),
        'a4500secure': ('NVIDIA RTX A4500', 'A4500', '0.27', 'SECURE'),
        'a5000': ('NVIDIA RTX A5000', 'A5000', '0.30', 'SECURE'),
        '4000ada': ('NVIDIA RTX 4000 Ada Generation', '4000 Ada', '0.20', 'COMMUNITY'),
        'a40': ('NVIDIA A40', 'A40', '0.59', 'SECURE'),
        'a6000': ('NVIDIA RTX A6000', 'A6000', '0.59', 'SECURE'),
    }[args.gpu]
    large_gpu = args.gpu in {'a40', 'a6000'}
    public_key = args.ssh_public_key.read_text().strip()
    if not public_key.startswith(('ssh-ed25519 ', 'ssh-rsa ', 'ecdsa-sha2-')) or '\n' in public_key:
        raise ValueError('Provide one SSH public key, never a private key')
    plan = ROOT / 'data/processed/extraction_planning/archive-a116a630'
    suffix = f'{args.gpu}-high075' if args.high075_a40 else args.gpu
    dest = plan.parent / f'runpod-package-{suffix}'
    dest.mkdir(parents=True, exist_ok=True)
    inventory = json.loads((plan / 'inventory.json').read_text())
    sources = [plan / 'system-prompt.txt', plan / 'job-extraction.schema.json']
    sources += sorted((ROOT / 'scripts/runpod').glob('*.sh'))
    sources += [ROOT / 'scripts/runpod/control.py',
                ROOT / 'scripts/runpod/stratified_sample.py']
    if args.high075_a40:
        sources.append(ROOT / 'scripts/runpod/prepare_input.py')
    names = []
    for source in sources:
        shutil.copyfile(source, dest / source.name)
        names.append(source.name)
    readme = ('docs/runpod-a40-high075.md' if args.high075_a40
              else 'docs/runpod-extraction-setup.md')
    for source, name in [(ROOT / 'backend/src/skillgap/market/extraction_gpu.py', 'extract.py'),
                         (ROOT / readme, 'README.md')]:
        shutil.copyfile(source, dest / name)
        names.append(name)
    if args.high075_a40:
        selected = json.loads((ROOT / 'data/processed/extraction_planning/high_score_075/'
                               'runpod-buckets-01-47.jsonl.gz.manifest.json').read_text())
        input_rows = selected['output_rows']
        input_sha256 = selected['output_sha256']
    else:
        input_rows = inventory['counts']['retained']['rows']
        input_sha256 = inventory['archive_sha256']['retained']
    manifest = {
        'input_rows': input_rows,
        'input_sha256': input_sha256,
        'engine': 'vllm', 'engine_revision': IMAGE,
        'model': {'repository': 'Qwen/Qwen3.5-4B',
                  'revision': '851bf6e806efd8d0a36b00ddf55e13ccb7b8cd0a', 'dtype': 'bfloat16'}}
    if args.high075_a40:
        manifest['selection'] = selected
        manifest['source_retained_sha256'] = inventory['archive_sha256']['retained']
    (dest / 'package.json').write_text(json.dumps(manifest, indent=2) + '\n')
    (dest / 'input.sha256').write_text(manifest['input_sha256'] + '  retained.jsonl.gz\n')
    names += ['package.json', 'input.sha256']
    archive = dest.parent / f'runpod-extraction-package-{suffix}.tar.gz'
    with tarfile.open(archive, 'w:gz') as bundle:
        for name in sorted(names):
            bundle.add(dest / name, arcname=name)
    encoded = base64.b64encode(archive.read_bytes()).decode()
    command = ("set -euo pipefail; mkdir -p /workspace/job-extraction; "
               "printf '%s' '" + encoded + "' | base64 -d | tar -xz --no-same-owner --no-same-permissions -C /workspace/job-extraction; "
               "exec /bin/bash /workspace/job-extraction/bootstrap.sh")
    config = {
        'name': f'tech-extraction-{suffix}', 'image': IMAGE, 'cloud': cloud,
        'gpu': {'id': gpu_id, 'count': 1, 'minCudaVersion': '12.9'},
        'disk': 30, 'mounts': {'persistent': {'size': 60, 'path': '/workspace'}},
        'ports': ['22/tcp'], 'startSsh': True,
        'entrypoint': ['/bin/bash', '-lc'], 'cmd': [command],
        'env': {'PUBLIC_KEY': public_key,
                'EXTRACTION_STOP_API_KEY': '{{ RUNPOD_SECRET_job_stop_api_key }}',
                'GPU_NAME': gpu_name, 'EXPECTED_CLOUD': cloud,
                'MAX_GPU_RATE_USD': gpu_rate,
                'MAX_TOTAL_RATE_USD': '0.62' if large_gpu else '0.30',
                'SPEND_TARGET_USD': '9' if args.high075_a40 else '12',
                'EXTRACTION_RUN_NAME': 'high075-buckets-01-47-qwen35-a40-v1'
                if args.high075_a40 else f'a116a630-qwen35-vllm-{gpu_name}',
                'VLLM_MAX_NUM_SEQS': '16' if large_gpu else '8',
                'VLLM_MAX_NUM_BATCHED_TOKENS': '16384' if large_gpu else '8192',
                'EXTRACTION_CONCURRENCY': '16' if large_gpu else '8',
                'PYTHONUNBUFFERED': '1'}}
    path = dest.parent / f'runpod-{suffix}.json'
    path.write_text(json.dumps(config, indent=2) + '\n')
    print(path)
    print(archive)


if __name__ == '__main__':
    main()
