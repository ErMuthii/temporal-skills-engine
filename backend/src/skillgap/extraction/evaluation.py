"""Reproducible development baselines; assisted labels are not accuracy evidence."""

import hashlib
import importlib.metadata
import json
import subprocess
from pathlib import Path
from typing import Any
from uuid import uuid4

from skillgap.annotation.io import write_json
from skillgap.annotation.skill_dataset import _load, _metrics
from skillgap.annotation.skills import SkillSuggestionSet
from skillgap.extraction.engine import Method, extract
from skillgap.ingestion.manifest import utc_now
from skillgap.services.import_vacancies import checked_vacancies


def evaluate_baselines(data_root: Path) -> dict[str, Any]:
    checked_vacancies(data_root)
    _, vacancies, labels, _, hashes = _load(data_root)
    keys = sorted(
        key
        for key, label in labels.items()
        if label.review_method == "manual"
        and label.decision != "deferred"
        and vacancies[key].partition == "development"
    )
    if not keys:
        raise ValueError("No independently reviewed development roles available")
    root = Path(__file__).resolve().parents[4]
    code_hash = hashlib.sha256()
    for path in sorted((root / "backend/src").rglob("*.py")):
        code_hash.update(str(path.relative_to(root)).encode())
        code_hash.update(path.read_bytes())
    run_id = str(uuid4())
    generated = utc_now().isoformat()
    results: dict[str, Any] = {}
    methods: list[Method] = ["dictionary", "gliner", "hybrid"]
    for method in methods:
        proposals: dict[str, SkillSuggestionSet] = {}
        elapsed = 0.0
        metadata: dict[str, Any] = {}
        for index, key in enumerate(keys, start=1):
            print(f"{method}: role {index}/{len(keys)}", flush=True)
            result = extract(vacancies[key].description_text, method)
            elapsed += result.latency_ms
            metadata = result.model_dump(
                mode="json", exclude={"mentions", "counts", "latency_ms", "source_text_hash"}
            )
            proposals[key] = SkillSuggestionSet(
                vacancy_key=key,
                source_text_hash=vacancies[key].source_text_hash,
                run_id=run_id,
                model_id=result.model_id or "local-vocabulary",
                model_revision=result.model_revision or "not-applicable",
                generated_at=generated,
                threshold=result.threshold,
                blind_pilot=False,
                suggestions=result.mentions,
            )
        results[method] = {
            "metrics": _metrics(keys, labels, proposals),
            "configuration": metadata,
            "total_latency_ms": round(elapsed, 2),
        }
    # Fail closed if annotations changed while the experiment was running.
    if _load(data_root)[4] != hashes:
        raise ValueError("Experiment inputs changed; no completed report was saved")
    commit = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True, check=True
    ).stdout.strip()
    dirty = bool(
        subprocess.run(
            ["git", "status", "--porcelain"], cwd=root, capture_output=True, text=True, check=True
        ).stdout.strip()
    )
    report = {
        "schema_version": "development-baseline-comparison/v1",
        "run_id": run_id,
        "generated_at": generated,
        "git_commit": commit,
        "working_tree_dirty": dirty,
        "backend_source_sha256": code_hash.hexdigest(),
        "input_sha256": hashes,
        "packages": {name: importlib.metadata.version(name) for name in ("gliner", "torch")},
        "cohort": {
            "manual_development_roles": len(keys),
            "vacancy_keys": keys,
            "assisted_roles_excluded": sum(
                label.review_method == "assisted" for label in labels.values()
            ),
            "holdout_roles_evaluated": 0,
        },
        "interpretation": "Development comparison, not held-out test performance. GLiNER is "
        "pretrained, not fine-tuned. Dictionary and hybrid use the same local "
        "taxonomy. Model scores are not calibrated probabilities. Latency "
        "includes initial model loading; this is not a speed benchmark.",
        "methods": results,
    }
    output = data_root / "processed" / "baseline_experiments" / run_id / "report.json"
    write_json(output, report)
    print(
        json.dumps(
            {
                "report": str(output),
                "manual_roles": len(keys),
                "methods": {name: value["metrics"]["span_f1"] for name, value in results.items()},
            },
            indent=2,
        )
    )
    return report
