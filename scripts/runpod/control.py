"""Budget watchdog and documented Runpod v2 stop requests. Never terminates Pods."""
import argparse
import fcntl
import json
import os
import subprocess
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path('/workspace/job-extraction')
PRIVATE = Path('/workspace/.job-extraction-control')


def api(method, suffix='', body=None):
    config = json.loads((PRIVATE / 'credentials.json').read_text())
    pod_id = urllib.parse.quote(config['pod_id'], safe='')
    req = urllib.request.Request(
        f'https://api.runpod.io/v2/pods/{pod_id}{suffix}', method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={'Authorization': 'Bearer ' + config['key'], 'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=30) as response:
        return json.load(response)


def initialize():
    PRIVATE.mkdir(parents=True, exist_ok=True)
    PRIVATE.chmod(0o700)
    key = os.environ.get('EXTRACTION_STOP_API_KEY', '').strip()
    pod_id = os.environ.get('RUNPOD_POD_ID', '').strip()
    if not pod_id or not key or '{{' in key:
        raise RuntimeError('Missing Pod ID or unresolved job_stop_api_key secret; stop Pod manually')
    path = PRIVATE / 'credentials.json'
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w') as stream:
        json.dump({'key': key, 'pod_id': pod_id}, stream)
    path.chmod(0o600)
    # Persist the original deadline across container restarts and stopped periods.
    state_path = PRIVATE / 'window.json'
    if not state_path.exists():
        now = time.time()
        state_path.write_text(json.dumps({'pod_id': pod_id, 'started_at': now,
                                         'deadline': now + 72 * 3600}))
    state = json.loads(state_path.read_text())
    if state['pod_id'] != pod_id:
        # Runpod migration changes the Pod ID while carrying the host-local
        # volume forward. Preserve the original start and budget deadline.
        state.setdefault('previous_pod_ids', []).append(state['pod_id'])
        state['pod_id'] = pod_id
    pod = api('GET')
    if pod.get('id') != pod_id:
        raise RuntimeError('Stop credential lookup returned the wrong Pod')
    if 'stop' not in pod.get('actions', []):
        raise RuntimeError('Pod does not currently advertise the stop action')
    rate = float(pod['cost'])
    if rate > float(os.environ.get('MAX_GPU_RATE_USD', '0.19')) + 0.000001:
        raise RuntimeError('GPU price exceeds configured maximum; stopping Pod')
    if pod.get('cloud') != os.environ.get('EXPECTED_CLOUD', 'COMMUNITY'):
        raise RuntimeError('Pod cloud tier differs from configured tier')
    version = tuple(int(x) for x in str(pod.get('cudaVersion', '0.0')).split('.')[:2])
    if version < (12, 9):
        raise RuntimeError('Host reports CUDA below 12.9; stopping Pod')
    all_in = rate + 90 * 0.10 / (30 * 24)
    if all_in > float(os.environ.get('MAX_TOTAL_RATE_USD', '0.30')) + 0.000001:
        raise RuntimeError('Estimated total hourly price exceeds configured maximum; stopping Pod')
    budget = float(os.environ.get('SPEND_TARGET_USD', '12'))
    state['estimated_running_rate'] = all_in
    state['deadline'] = min(state['deadline'], state['started_at'] + budget / all_in * 3600)
    state_path.write_text(json.dumps(state, indent=2))
    # An early manual stop can be resumed within the original budget window.
    if time.time() < state['deadline']:
        (ROOT / 'STOP').unlink(missing_ok=True)
    print(json.dumps({'watchdog': 'armed', 'pod_id': pod_id,
                      'estimated_running_rate': all_in,
                      'deadline_epoch': state['deadline']}), flush=True)


def worker_active():
    path = ROOT / 'output/.lock'
    if not path.exists():
        return False
    with path.open('a') as stream:
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return False
        except BlockingIOError:
            return True


def finish(reason):
    PRIVATE.mkdir(parents=True, exist_ok=True)
    with (PRIVATE / 'stop.lock').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        print('Preparing Pod stop: ' + reason, flush=True)
        (ROOT / 'STOP').touch()
        # The normal wrapper has already drained. The independent watchdog allows
        # at most 20 minutes for in-flight requests; local disk survives a stop.
        grace = time.monotonic() + 1200
        while worker_active() and time.monotonic() < grace:
            time.sleep(2)
        if (ROOT / 'backup.sh').exists():
            try:
                subprocess.run(['bash', str(ROOT / 'backup.sh'), 'once'],
                               cwd=ROOT, check=True, timeout=600)
            except (subprocess.SubprocessError, OSError):
                print('Backup incomplete. Preserve Pod volume for recovery.', flush=True)
        for attempt in range(10):
            try:
                pod = api('GET')
                if pod.get('status') == 'EXITED':
                    print('Pod is stopped.', flush=True)
                    return
                response = api('POST', '/action', {'action': 'stop'})
                if response.get('id') != pod['id']:
                    raise RuntimeError('Unexpected stop response')
                print('Stop requested. Confirm EXITED/Stopped in Runpod console.', flush=True)
                return
            except Exception as exc:
                # Do not print credential-bearing request headers or response bodies.
                print(f'Stop attempt {attempt+1} failed: {type(exc).__name__}', flush=True)
                time.sleep(10)
        raise RuntimeError('Automatic stop failed; STOP THE POD IN THE CONSOLE NOW')


def watchdog():
    while True:
        state = json.loads((PRIVATE / 'window.json').read_text())
        # An automatically allocated Pod may start while nobody is at the terminal.
        # Stop it before it spends the extraction budget waiting for Drive setup.
        if (time.time() >= state['started_at'] + 2 * 3600
                and not (ROOT / 'input/retained.jsonl.gz').exists()
                and not worker_active()):
            finish('input archive absent two hours after bootstrap')
            time.sleep(60)
            continue
        if time.time() >= state['deadline']:
            finish('time/budget window reached')
            # Keep retrying if the provider has not stopped this container.
            time.sleep(60)
        else:
            time.sleep(min(30, state['deadline'] - time.time()))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=['initialize', 'watchdog', 'stop', 'remaining'])
    args = parser.parse_args()
    if args.action == 'initialize':
        initialize()
    elif args.action == 'watchdog':
        watchdog()
    elif args.action == 'stop':
        finish('completion, error or requested stop')
    else:
        state = json.loads((PRIVATE / 'window.json').read_text())
        print(max(0, (state['deadline'] - time.time()) / 3600))


if __name__ == '__main__':
    main()
