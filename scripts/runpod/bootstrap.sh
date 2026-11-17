#!/usr/bin/env bash
set -euo pipefail
cd /workspace/job-extraction
umask 077
mkdir -p logs input output /root/.ssh /run/sshd /workspace/.config/rclone
exec > >(tee -a logs/bootstrap.log) 2>&1
export HF_HOME=/workspace/cache/huggingface
export HF_HUB_CACHE=/workspace/cache/huggingface/hub
export VLLM_CACHE_ROOT=/workspace/cache/vllm
export RCLONE_CONFIG=/workspace/.config/rclone/rclone.conf
export DEBIAN_FRONTEND=noninteractive
finish() {
  trap - EXIT
  python3 control.py stop || echo 'STOP POD MANUALLY: automatic stop could not be confirmed'
  # Container exit is not a substitute for the stop API. Keep logs/terminal alive
  # long enough for manual intervention if stopping failed.
  sleep infinity
}
trap finish EXIT
python3 control.py initialize
unset EXTRACTION_STOP_API_KEY
python3 -u control.py watchdog >> logs/watchdog.log 2>&1 &
watchdog_pid=$!
apt-get update
apt-get install -y --no-install-recommends openssh-server tmux rclone rsync ca-certificates curl
usermod -p '*' root
python3 -m venv --system-site-packages /workspace/job-extraction/.client-venv
.client-venv/bin/python -m pip install 'jsonschema==4.23.0'
# This text-only image bundles torchcodec linked against CUDA 13, while its
# PyTorch/CUDA runtime is CUDA 12.9. vLLM treats torchcodec as optional.
python3 -m pip uninstall -y torchcodec
test -n "${PUBLIC_KEY:-}"
printf '%s\n' "$PUBLIC_KEY" > /root/.ssh/authorized_keys
chmod 700 /root/.ssh
chmod 600 /root/.ssh/authorized_keys
ssh-keygen -l -f /root/.ssh/authorized_keys >/dev/null
if [[ ! -f /etc/ssh/ssh_host_ed25519_key ]]; then
  ssh-keygen -q -t ed25519 -N '' -f /etc/ssh/ssh_host_ed25519_key
fi
cat > /etc/ssh/job-extraction.conf <<'CONF'
Port 22
ListenAddress 0.0.0.0
HostKey /etc/ssh/ssh_host_ed25519_key
AuthorizedKeysFile /root/.ssh/authorized_keys
PermitRootLogin prohibit-password
PubkeyAuthentication yes
PasswordAuthentication no
KbdInteractiveAuthentication no
UsePAM no
AllowTcpForwarding yes
Subsystem sftp internal-sftp
CONF
/usr/sbin/sshd -t -f /etc/ssh/job-extraction.conf
/usr/sbin/sshd -D -e -f /etc/ssh/job-extraction.conf >> logs/ssh.log 2>&1 &
ssh_pid=$!
printf '%s\n' 'export RCLONE_CONFIG=/workspace/.config/rclone/rclone.conf' \
  'export HF_HOME=/workspace/cache/huggingface' > /etc/profile.d/job-extraction.sh
python3 - <<'PY'
import torch, vllm
assert vllm.__version__ == '0.32.0', vllm.__version__
assert torch.cuda.is_available(), 'CUDA unavailable'
assert torch.cuda.device_count() == 1, 'Expected one GPU'
assert __import__('os').environ.get('GPU_NAME', 'A4500') in torch.cuda.get_device_name(0), 'Unexpected GPU'
print('Starting Qwen3.5-4B on', torch.cuda.get_device_name(0), flush=True)
PY
bash serve.sh >> logs/vllm.log 2>&1 &
model_pid=$!
echo 'SSH server started; vLLM is loading. Model HTTP port is private.'
# Any service failure ends this run and triggers a Pod stop request.
wait -n "$model_pid" "$ssh_pid" "$watchdog_pid"
