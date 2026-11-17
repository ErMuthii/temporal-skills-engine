"""Synthetic archive checkpoints, any-version retention, and deduplication accounting."""

import gzip
import json
from pathlib import Path

import pytest

from skillgap.ingestion.manifest import sha256_file
from skillgap.market import eligibility_filter as worker
from skillgap.market.cloud import CLOUD_PLAN_VERSION
from skillgap.market.corpus import OPENJOB_REPO, OPENJOB_REVISION, digest_json
from skillgap.market.eligibility_policy import choose_cutoff


def test_cutoff_respects_overall_and_role_group_retention():
    rows = [
        {"score": s, "label": "tech", "sampling_stratum": "ux_ui"} for s in (0.14, 0.7, 0.8, 0.9)
    ]
    rows += [{"score": 0.02, "label": "nontech", "sampling_stratum": "random"}]
    cutoff, _ = choose_cutoff(rows, target=0.98, group_target=0.95, min_group=2)
    assert cutoff == 0.14
    assert choose_cutoff([{**rows[0], "score": 0.0}], min_group=1)[0] == 0.0


def _archive(tmp_path: Path):
    pa = pytest.importorskip("pyarrow")
    pq = pytest.importorskip("pyarrow.parquet")

    def row(key, title, score, *, posted="2025-05-01T00:00:00Z", text=None):
        return {
            "id": key,
            "company_id": "synthetic-company",
            "record_quality": "full",
            "title": title,
            "posted_at": posted,
            "description_plain": text or f"score={score:.1f}. " + "Synthetic primary duties. " * 12,
        }

    batches = [
        [
            row("changing", "Member of technical staff", 0.1),
            row("food", "Food inspector", 0.1),
            row("short", "Cloud engineer", 0.8, text="Short"),
            row("old", "Software engineer", 0.8, posted="2024-01-01T00:00:00Z"),
        ],
        [
            row("changing", "Member of technical staff", 0.8),
            row("ux", "UX researcher", 0.8),
            row("ux-copy", "UX researcher", 0.8),
        ],
        [row("changing", "Member of technical staff", 0.7), row("food", "Food inspector", 0.1)],
    ]
    files = []
    root = tmp_path / "drive"
    for kind, rows in zip(("active", "changes", "closed"), batches, strict=True):
        name = f"data/{kind}/full/synthetic.parquet"
        path = root / "raw" / OPENJOB_REVISION / name
        path.parent.mkdir(parents=True, exist_ok=True)
        pq.write_table(pa.Table.from_pylist(rows), path)
        files.append(
            {
                "kind": kind,
                "path": name,
                "variant": "full",
                "partition_date": None,
                "bytes": path.stat().st_size,
                "sha256": sha256_file(path),
            }
        )
    plan = {
        "version": CLOUD_PLAN_VERSION,
        "repository": OPENJOB_REPO,
        "revision": OPENJOB_REVISION,
        "active_as_of": "2026-10-13T12:00:00+00:00",
        "files": files,
        "total_bytes": sum(f["bytes"] for f in files),
    }
    plan_path = tmp_path / "plan.json"
    plan_path.write_text(json.dumps({**plan, "plan_id": digest_json(plan)}))
    policy = {"cutoff": 0.5, "model_sha256": "synthetic-model"}
    policy_path = tmp_path / "policy.json"
    policy_path.write_text(json.dumps({**policy, "policy_id": digest_json(policy)}))
    return root, plan_path, policy_path


def test_archive_resume_retains_any_version_and_outputs_full_descriptions(tmp_path, monkeypatch):
    root, plan, policy = _archive(tmp_path)
    monkeypatch.setattr(worker, "load_model", lambda _: ({}, {"model_sha256": "synthetic-model"}))
    monkeypatch.setattr(
        worker,
        "score_records",
        lambda _, rows: [float(r["description_text"].split("score=")[1][:3]) for r in rows],
    )
    args = (tmp_path / "model", policy, plan, tmp_path / "out", tmp_path / "scratch")
    first = worker.run_archive(
        *args, drive_root=root, source_mode="drive", max_files=1, batch_size=2
    )
    assert not first["complete"] and first["completed_files"] == 1
    base = Path(first["run_dir"])
    initial = {p.name: p.read_bytes() for p in (base / "checkpoints").glob("*.json")}
    second = worker.run_archive(
        *args, drive_root=root, source_mode="drive", max_files=1, batch_size=2
    )
    assert second["completed_files"] == 2 and not second["complete"]
    for cache in (tmp_path / "scratch").glob("state-*/*.sqlite*"):
        cache.unlink()
    config_path = base / "config.json"
    config = json.loads(config_path.read_text())
    config.update(version="broad-tech-archive-filter/v1", worker_sha256=worker.COMPATIBLE_V1)
    config_path.write_text(json.dumps(config))
    final = worker.run_archive(*args, drive_root=root, source_mode="drive", batch_size=2)
    assert final["complete"] and final["completed_files"] == 3
    counts = final["consolidation"]["counts"]
    assert counts["retained"] == 2
    assert counts["rejected"] == counts["unresolved"] == counts["outside_date_window"] == 1
    assert counts["same_company_exact_text_duplicates"] == 1
    assert final["event_row_counts"]["source_rows"] == 9
    assert final["event_row_counts"]["omitted_duplicate_descriptions"] == 1
    assert json.loads(config_path.read_text()) == config
    with gzip.open(base / "retained.jsonl.gz", "rt") as stream:
        kept = [json.loads(line) for line in stream]
    assert {r["title"] for r in kept} == {"UX researcher", "Member of technical staff"}
    assert all(len(r["description_text"]) > 200 for r in kept)
    assert next(r for r in kept if r["posting_id"] == "changing")["eligibility_score"] == 0.8
    for name, contents in initial.items():
        assert (base / "checkpoints" / name).read_bytes() == contents
    part = next((base / "parts").glob("*.jsonl.gz"))
    part.write_bytes(b"Corrupt synthetic output")
    with pytest.raises(ValueError, match="corrupt"):
        worker.run_archive(*args, drive_root=root, source_mode="drive")
