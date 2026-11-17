import importlib.util
import json
from pathlib import Path

import pytest


@pytest.fixture
def control(tmp_path, monkeypatch):
    path = Path(__file__).resolve().parents[3] / "scripts/runpod/control.py"
    spec = importlib.util.spec_from_file_location("runpod_control", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "ROOT", tmp_path / "job")
    monkeypatch.setattr(module, "PRIVATE", tmp_path / "private")
    module.ROOT.mkdir()
    monkeypatch.setenv("RUNPOD_POD_ID", "synthetic-pod")
    monkeypatch.setenv("EXTRACTION_STOP_API_KEY", "synthetic-secret")
    monkeypatch.setenv("MAX_GPU_RATE_USD", "0.19")
    monkeypatch.setenv("SPEND_TARGET_USD", "18")
    return module


def test_deadline_survives_restart_and_rejects_higher_price(control, monkeypatch):
    pod = {"id": "synthetic-pod", "actions": ["stop"], "cost": 0.19,
           "cloud": "COMMUNITY", "cudaVersion": "12.9"}
    monkeypatch.setattr(control, "api", lambda *_args: pod)
    control.initialize()
    original = json.loads((control.PRIVATE / "window.json").read_text())
    control.initialize()
    assert json.loads((control.PRIVATE / "window.json").read_text()) == original
    assert (control.PRIVATE / "credentials.json").stat().st_mode & 0o777 == 0o600
    pod["cost"] = 0.29
    with pytest.raises(RuntimeError, match="price exceeds"):
        control.initialize()


def test_migrated_pod_keeps_original_budget_window(control, monkeypatch):
    pod = {"id": "synthetic-pod", "actions": ["stop"], "cost": 0.19,
           "cloud": "COMMUNITY", "cudaVersion": "12.9"}
    monkeypatch.setattr(control, "api", lambda *_args: pod)
    control.initialize()
    original = json.loads((control.PRIVATE / "window.json").read_text())
    monkeypatch.setenv("RUNPOD_POD_ID", "migrated-pod")
    pod["id"] = "migrated-pod"
    control.initialize()
    migrated = json.loads((control.PRIVATE / "window.json").read_text())
    assert migrated["pod_id"] == "migrated-pod"
    assert migrated["previous_pod_ids"] == ["synthetic-pod"]
    assert migrated["started_at"] == original["started_at"]
    assert migrated["deadline"] == original["deadline"]


def test_shutdown_requests_stop_and_never_termination(control, monkeypatch):
    calls = []

    def api(method, suffix="", body=None):
        calls.append((method, suffix, body))
        return {"id": "synthetic-pod", "status": "RUNNING"}

    monkeypatch.setattr(control, "api", api)
    control.finish("synthetic completion")
    assert (control.ROOT / "STOP").exists()
    assert calls == [("GET", "", None), ("POST", "/action", {"action": "stop"})]
