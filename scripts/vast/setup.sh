#!/usr/bin/env bash
# Run inside nvidia/cuda:12.4.1-devel-ubuntu22.04, with Vast SSH launch mode.
set -euo pipefail
cd /workspace/job-extraction
export DEBIAN_FRONTEND=noninteractive
apt-get update
apt-get install -y build-essential cmake git curl ca-certificates libssl-dev \
  libcurl4-openssl-dev python3 python3-venv tmux rsync rclone unzip
nvcc --version | grep 'release 12.4'
nvidia-smi
test "$(nvidia-smi --query-gpu=name --format=csv,noheader | wc -l)" -eq 2
python3 -m venv .venv
.venv/bin/pip install 'jsonschema==4.23.0'
mkdir -p input output logs models
revision=$(python3 -c 'import json; print(json.load(open("package.json"))["engine_revision"])')
if [[ ! -d llama.cpp/.git ]]; then
  git init llama.cpp
  git -C llama.cpp remote add origin https://github.com/ggml-org/llama.cpp.git
fi
git -C llama.cpp fetch --depth 1 origin "$revision"
git -C llama.cpp checkout --detach "$revision"
cmake -S llama.cpp -B llama.cpp/build -DCMAKE_BUILD_TYPE=Release \
  -DGGML_CUDA=ON -DCMAKE_CUDA_ARCHITECTURES=86 \
  -DLLAMA_BUILD_TESTS=OFF -DLLAMA_BUILD_EXAMPLES=OFF -DLLAMA_BUILD_UI=OFF
cmake --build llama.cpp/build --config Release --target llama-server -j 8
.venv/bin/python - <<'PY'
import hashlib, json, pathlib, subprocess
m = json.load(open('package.json'))['model']
path = pathlib.Path('models') / m['file']
url = f"https://huggingface.co/{m['repository']}/resolve/{m['revision']}/{m['file']}"
subprocess.run(['curl', '--fail', '--location', '--retry', '5', '--continue-at', '-',
                '--output', str(path), url], check=True)
h = hashlib.sha256()
with path.open('rb') as f:
    for chunk in iter(lambda: f.read(8*1024*1024), b''): h.update(chunk)
if h.hexdigest() != m['sha256']: raise SystemExit('Model checksum mismatch')
print('Model checksum verified')
PY
.venv/bin/pip freeze > environment.txt
llama.cpp/build/bin/llama-server --version > logs/engine-version.txt 2>&1
llama.cpp/build/bin/llama-server --list-devices > logs/gpu-devices.txt 2>&1
cat logs/gpu-devices.txt
echo 'Setup complete. Next configure Drive, download input, and start the GPU servers.'
