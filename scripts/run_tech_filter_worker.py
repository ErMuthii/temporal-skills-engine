"""Run one resumable archive job, retaining TLS verification and retrying network failures."""

import argparse
import fcntl
import json
import os
import shutil
import signal
import subprocess
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

BOOTSTRAP = (
    "import ssl, truststore, runpy; "
    "truststore.inject_into_ssl(); "
    "ctx=ssl.create_default_context(); "
    "assert ctx.check_hostname and ctx.verify_mode==ssl.CERT_REQUIRED; "
    "runpy.run_module('skillgap.market.eligibility_filter',run_name='__main__')"
)
NETWORK_ERRORS = {
    "ConnectError", "ConnectTimeout", "ReadTimeout", "WriteTimeout", "PoolTimeout",
    "ReadError", "WriteError", "RemoteProtocolError", "ProxyError",
}


def write(path, value):
    temporary = path.with_suffix(path.suffix + ".supervisor.tmp")
    temporary.write_text(json.dumps(value, indent=2) + "\n")
    temporary.replace(path)


def supervise(record_path):
    record_path = record_path.resolve()
    root = Path(__file__).resolve().parents[1]
    record = json.loads(record_path.read_text())
    command = record["command"]
    module = command.index("-m")
    assert command[module + 1] == "skillgap.market.eligibility_filter"
    args = command[module + 2:]
    output = Path(args[args.index("--output-root") + 1])
    child_command = [command[0], "-u", "-c", BOOTSTRAP, *args]
    child = None
    sleep_helper = None

    def interrupted(*_):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, interrupted)
    with record_path.with_suffix(".supervisor.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        caffeinate = shutil.which("caffeinate")
        if caffeinate:
            sleep_helper = subprocess.Popen(
                [caffeinate, "-i", "-w", str(os.getpid())], stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
            )
        record.update(supervisor_pid=os.getpid(), supervisor_state="starting",
                      supervisor_script=str(Path(__file__).resolve()),
                      tls="system trusted certificates; certificate and hostname verification enabled")
        if sleep_helper:
            record["idle_sleep_inhibitor_pid"] = sleep_helper.pid
        write(record_path, record)
        attempts = 0
        try:
            while True:
                record = json.loads(record_path.read_text())
                env = {**os.environ, "PYTHONPATH": str(root / "backend/src"),
                       "OMP_NUM_THREADS": "2", "OPENBLAS_NUM_THREADS": "1"}
                with Path(record["log"]).open("a") as log:
                    child = subprocess.Popen(
                        child_command, cwd=root, env=env, stdin=subprocess.DEVNULL,
                        stdout=log, stderr=subprocess.STDOUT, start_new_session=True,
                    )
                record.update(previous_pid=record["pid"], pid=child.pid,
                              supervisor_state="running", network_retry_count=attempts,
                              restarted_at=datetime.now(UTC).isoformat())
                write(record_path, record)
                print(f"Archive supervisor launched worker {child.pid}; network retries {attempts}", flush=True)
                result = child.wait()
                statuses = [p for p in output.glob("*/status.json")
                            if json.loads(p.read_text()).get("worker_pid") == child.pid]
                status_path = statuses[0] if statuses else None
                status = json.loads(status_path.read_text()) if status_path else {}
                if result == 0 or status.get("error_type") not in NETWORK_ERRORS:
                    record.update(supervisor_state="complete" if status.get("complete") else "stopped",
                                  exit_code=result, finished_at=datetime.now(UTC).isoformat())
                    write(record_path, record)
                    return result
                attempts += 1
                delay = min(300, 30 * 2 ** min(attempts - 1, 4))
                next_retry = (datetime.now(UTC) + timedelta(seconds=delay)).isoformat()
                record.update(supervisor_state="waiting_network_retry", network_retry_count=attempts,
                              next_retry_at=next_retry)
                write(record_path, record)
                if status_path:
                    status.update(stage="waiting_network_retry", supervisor_pid=os.getpid(),
                                  next_retry_at=next_retry, network_retry_count=attempts)
                    write(status_path, status)
                print(f"Transient {status.get('error_type')}; retrying saved archive job in {delay}s", flush=True)
                time.sleep(delay)
        except KeyboardInterrupt:
            record.update(supervisor_state="interrupted", finished_at=datetime.now(UTC).isoformat())
            write(record_path, record)
            return 130
        finally:
            if child is not None and child.poll() is None:
                child.send_signal(signal.SIGINT)
                try:
                    child.wait(timeout=30)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--record", type=Path, required=True)
    raise SystemExit(supervise(parser.parse_args().record))
