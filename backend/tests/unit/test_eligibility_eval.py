"""Bounded title-rule audits use synthetic source rows, not private job data."""

import json
from datetime import date
from pathlib import Path

import pytest
from test_cloud_workflow import synthetic_inputs

from skillgap.market import cloud
from skillgap.market.cloud import run_files
from skillgap.market.eligibility_eval import (
    _selected_files,
    create_eligibility_sample,
    evaluate_eligibility_review,
)


def test_selected_files_respects_count_and_byte_budget():
    entries = [
        {"path": f"file-{index}", "kind": kind, "bytes": 10}
        for index, kind in enumerate(("active", "changes", "closed"))
    ]
    plan = {"files": entries}
    completed = {entry["path"]: {} for entry in entries}
    assert len(_selected_files(plan, completed, "seed", 1, 30)) == 1
    assert len(_selected_files(plan, completed, "seed", 3, 20)) == 2
    with pytest.raises(ValueError, match="No verified source files"):
        _selected_files(plan, completed, "seed", 3, 9)


def test_eligibility_sample_and_independent_review(tmp_path, monkeypatch):
    root, scratch, plan_path, _ = synthetic_inputs(tmp_path)
    monkeypatch.setattr(cloud, "download", lambda *args: pytest.fail("Unexpected download"))
    run_files(root, scratch, plan_path, max_files=1)
    kwargs = {
        "start": date(2026, 5, 1),
        "end": date(2026, 6, 1),
        "count": 6,
        "max_files": 2,
        "max_input_bytes": 100_000,
    }
    with pytest.raises(ValueError, match="every planned source checkpoint"):
        create_eligibility_sample(root, plan_path, **kwargs)
    run_files(root, scratch, plan_path, max_files=1)
    sampled = create_eligibility_sample(root, plan_path, **kwargs)
    assert sampled == create_eligibility_sample(root, plan_path, **kwargs)
    assert sampled["source_complete"] is True
    assert sampled["sample_by_stratum"] == {"accepted": 4, "rejected_random": 2}
    sample_dir = Path(sampled["sample_dir"])
    with pytest.raises(ValueError, match="Unreviewed"):
        evaluate_eligibility_review(sample_dir, sample_dir / "review-template.jsonl")
    sample_rows = [
        json.loads(line) for line in (sample_dir / "sample.jsonl").read_text().split("\n")
        if line.strip()
    ]
    review_file = tmp_path / "review.jsonl"
    review_file.write_text("".join(
        json.dumps({
            "posting_key": row["posting_key"],
            "technical_role": row["stratum"] == "accepted",
        }) + "\n" for row in sample_rows
    ))
    report = evaluate_eligibility_review(sample_dir, review_file)
    assert report["by_stratum"]["accepted"]["technical_fraction"] == 1
    assert report["by_stratum"]["rejected_random"]["technical_fraction"] == 0
    assert "Do not pool" in report["interpretation"]

    review_file.write_text(review_file.read_text().splitlines()[0] + "\n")
    with pytest.raises(ValueError, match="exactly one review"):
        evaluate_eligibility_review(sample_dir, review_file)


def test_fresh_eligibility_sample_excludes_development_postings(tmp_path, monkeypatch):
    root, scratch, plan_path, _ = synthetic_inputs(tmp_path)
    monkeypatch.setattr(cloud, "download", lambda *args: pytest.fail("Unexpected download"))
    run_files(root, scratch, plan_path, max_files=2)
    base = {"start": date(2026, 5, 1), "end": date(2026, 6, 1),
            "count": 3, "max_files": 2, "max_input_bytes": 100_000}
    development = create_eligibility_sample(root, plan_path, **base, seed="development")
    fresh = create_eligibility_sample(
        root, plan_path, **base, seed="fresh-evaluation",
        exclude_sample_dir=Path(development["sample_dir"]),
    )
    def keys(sample_dir):
        return {json.loads(line)["posting_key"] for line in
                (Path(sample_dir) / "sample.jsonl").read_text().split("\n") if line.strip()}
    assert keys(development["sample_dir"]).isdisjoint(keys(fresh["sample_dir"]))
    manifest = json.loads((Path(fresh["sample_dir"]) / "manifest.json").read_text())
    assert manifest["excluded_sample_id"] == development["sample_id"]
