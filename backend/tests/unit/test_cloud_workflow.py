"""Cloud worker tested on a local synthetic mounted-folder substitute, no real Drive."""

import asyncio
import gzip
import json
import zipfile
from copy import deepcopy
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest

from skillgap.ingestion.manifest import sha256_file
from skillgap.market import cloud
from skillgap.market.cloud import (
    CLOUD_PLAN_VERSION,
    build_full_plan,
    checkpoint_paths,
    load_full_plan,
    run_files,
    seal,
)
from skillgap.market.cloud_corpus import consolidate_cloud_run
from skillgap.market.colab_package import build_package
from skillgap.market.corpus import OPENJOB_REPO, OPENJOB_REVISION, load_corpus
from skillgap.market.service import import_corpus


def synthetic_inputs(tmp_path):
    pa = pytest.importorskip("pyarrow")
    pq = pytest.importorskip("pyarrow.parquet")
    drive_root = tmp_path / "drive-project"
    scratch_root = tmp_path / "runtime-scratch"
    plan = {
        "version": CLOUD_PLAN_VERSION,
        "repository": OPENJOB_REPO,
        "revision": OPENJOB_REVISION,
        "active_as_of": "2026-10-13T13:00:00Z",
        "scope": "Synthetic full inventory",
        "files": [],
    }
    for index in range(2):
        entry = {
            "path": f"data/changes/full/date=2026-06-15/p{index}.parquet",
            "kind": "changes",
            "variant": "full",
            "partition_date": "2026-06-15",
        }
        file = drive_root / "raw" / OPENJOB_REVISION / entry["path"]
        file.parent.mkdir(parents=True, exist_ok=True)
        rows = []
        for number in range(3):
            text = (
                "ReactJS, Python and MySQL build the application. " * 8
                if number == 0
                else "Build robust products with a collaborative team. " * 8
            )
            rows.append(
                {
                    "posting_id": f"synthetic:employer/{index}-{number}",
                    "lifecycle_id": f"synthetic:employer/{index}-{number}:1",
                    "lifecycle_sequence": 1,
                    "title": "Software Engineer" if number < 2 else "Accountant",
                    "company_id": 3,
                    "event_type": "active_update",
                    "schema_version": "1.0.0",
                    "event_time": "2026-06-15T10:00:00Z",
                    "posted_at": "2026-05-15T10:00:00Z",
                    "first_seen_at": "2026-05-16T10:00:00Z",
                    "country": "United States",
                    "apply_url": "https://example.com/job",
                    "source_payload": "{}",
                    "normalized_payload": json.dumps(
                        {"description_plain": text + "\u2028Additional content"}
                    ),
                }
            )
        pq.write_table(pa.Table.from_pylist(rows), file)
        entry.update(sha256=sha256_file(file), bytes=file.stat().st_size)
        plan["files"].append(entry)
    plan["total_bytes"] = sum(item["bytes"] for item in plan["files"])
    plan = seal(plan, "plan_id")
    plan_path = tmp_path / "full-plan.json"
    plan_path.write_text(json.dumps(plan))
    return drive_root, scratch_root, plan_path, plan


def test_full_plan_includes_all_parts_and_only_manifest_current_shards():
    inventory = []
    manifest = {"active": {"as_of": "2026-10-13T13:00:00Z", "full": {"shards": {}}}}
    for kind, suffix in (
        ("active", "current/s0"),
        ("active", "current/s1"),
        ("changes", "date=2026-06-15/p0"),
        ("changes", "date=2026-06-15/p1"),
        ("closed", "date=2026-06-15/c0"),
    ):
        path = f"data/{kind}/full/{suffix}.parquet"
        inventory.append({"rfilename": path, "size": 10, "lfs": {"sha256": "a" * 64}})
        if kind == "active":
            manifest["active"]["full"]["shards"][suffix] = {
                "path": path,
                "bytes": 10,
                "sha256": "a" * 64,
            }
    inventory.append(
        {
            "rfilename": "data/active/full/current/orphan.parquet",
            "size": 10,
            "lfs": {"sha256": "a" * 64},
        }
    )
    inventory.append(
        {
            "rfilename": "data/changes/minimal/date=2026-06-15/p0.parquet",
            "size": 5,
            "lfs": {"sha256": "a" * 64},
        }
    )
    result = build_full_plan({"sha": OPENJOB_REVISION, "siblings": inventory}, manifest)
    assert result["file_counts"] == {"active": 2, "changes": 2, "closed": 1}
    assert result["total_bytes"] == 50
    assert all(
        "minimal" not in entry["path"] and "orphan" not in entry["path"]
        for entry in result["files"]
    )
    manifest["active"]["full"]["shards"]["current/s0"]["sha256"] = "b" * 64
    with pytest.raises(ValueError, match="disagree"):
        build_full_plan({"sha": OPENJOB_REVISION, "siblings": inventory}, manifest)


def test_worker_resume_alias_normalization_zero_skills_and_determinism(tmp_path, monkeypatch):
    root, scratch, path, plan = synthetic_inputs(tmp_path)
    monkeypatch.setattr(cloud, "download", lambda *args: pytest.fail("No network should be used"))
    first = run_files(root, scratch, path, max_files=1)
    assert first["newly_completed_files"] == 1
    assert not first["complete"]
    second = run_files(root, scratch, path, max_files=1)
    assert second["newly_completed_files"] == 1 and second["complete"]
    assert second["counts_in_visited_files"]["technical_event_rows"] == 4
    assert second["counts_in_visited_files"]["zero_skill_event_rows"] == 2
    third = run_files(root, scratch, path, max_files=2, verify_raw=True)
    assert third["newly_completed_files"] == 0
    assert third["previously_completed_files"] == 2
    _, output, checkpoint = checkpoint_paths(root, first["run_id"], plan["files"][0])
    with gzip.open(output, "rt", encoding="utf-8") as handle:
        records = [json.loads(line) for line in handle]
    assert len(records) == 2
    mentions = records[0]["extraction"]["mentions"]
    assert any(
        item["surface"] == "ReactJS" and item["skill_id"] == "skill:react" for item in mentions
    )
    assert "\u2028" in records[0]["posting"]["description_text"]
    assert (
        records[0]["posting"]["source_metadata"]["deduplication_status"]
        == "pending_global_consolidation"
    )
    digest = sha256_file(output)
    # A file missing after a runtime/Drive sync interruption is deterministically rebuilt.
    output.unlink()
    recovered = run_files(root, scratch, path, max_files=1)
    assert recovered["newly_completed_files"] == 1
    assert sha256_file(output) == digest
    assert checkpoint.exists()
    assert not list(scratch.iterdir())  # Only the worker's temporary directories were removed.


def test_consolidation_requires_full_inventory_and_preserves_evidence(tmp_path, monkeypatch):
    root, scratch, path, _ = synthetic_inputs(tmp_path)
    monkeypatch.setattr(cloud, "download", lambda *args: pytest.fail("No network should be used"))
    run_files(root, scratch, path, max_files=1)
    with pytest.raises(ValueError, match="Full corpus requires 2 completed files"):
        consolidate_cloud_run(
            root, scratch, path, start=date(2026, 5, 1), end=date(2026, 6, 1)
        )
    pilot = consolidate_cloud_run(
        root, scratch, path, start=date(2026, 5, 1), end=date(2026, 6, 1),
        allow_partial=True,
    )
    assert pilot["source_complete"] is False and pilot["posting_count"] == 2
    with pytest.raises(ValueError, match="Partial cloud corpus"):
        asyncio.run(import_corpus(None, Path(pilot["corpus_path"])))

    run_files(root, scratch, path, max_files=1)
    finished = consolidate_cloud_run(
        root, scratch, path, start=date(2026, 5, 1), end=date(2026, 6, 1)
    )
    assert finished["source_complete"] is True
    assert finished["posting_count"] == 2
    assert finished["exclusions"]["same_company_exact_text_duplicate"] == 2
    corpus_path = Path(finished["corpus_path"])
    manifest, postings = load_corpus(corpus_path)
    assert manifest["completed_source_files"] == 2
    assert len({row.posting_key for row in postings}) == 2
    assert {row.country for row in postings} == {"United States"}
    assert {row.country_basis for row in postings} == {"supplier_iso3166_exact_name"}
    assert {row.source_metadata["supplier_country_raw"] for row in postings} == {
        "United States"
    }
    with gzip.open(corpus_path / "extractions.jsonl.gz", "rt", encoding="utf-8") as handle:
        evidence = [json.loads(line) for line in handle]
    assert {row["posting_key"] for row in evidence} == {
        row.posting_key for row in postings
    }
    by_key = {row.posting_key: row for row in postings}
    assert any(
        mention["surface"] == "ReactJS" and mention["skill_id"] == "skill:react"
        and by_key[row["posting_key"]].description_text[
            mention["start_char"] : mention["end_char"]
        ] == "ReactJS"
        for row in evidence for mention in row["extraction"]["mentions"]
    )
    assert consolidate_cloud_run(
        root, scratch, path, start=date(2026, 5, 1), end=date(2026, 6, 1)
    )["corpus_id"] == finished["corpus_id"]


def test_consolidation_collapses_updates_and_excludes_date_conflicts(tmp_path, monkeypatch):
    root, scratch, path, plan = synthetic_inputs(tmp_path)
    monkeypatch.setattr(cloud, "download", lambda *args: pytest.fail("No network should be used"))
    run = run_files(root, scratch, path, max_files=2)
    _, output, checkpoint_path = checkpoint_paths(
        root, run["run_id"], plan["files"][0]
    )
    with gzip.open(output, "rt", encoding="utf-8") as handle:
        original = [json.loads(line) for line in handle]
    later_version = deepcopy(original[0])
    later_version["posting"]["source_metadata"]["event_time"] = "2026-06-16T10:00:00Z"
    later_version["posting"]["row_sha256"] = "a" * 64
    conflicting_date = deepcopy(original[1])
    conflicting_date["posting"]["posted_at"] = "2026-05-16T10:00:00Z"
    conflicting_date["posting"]["source_metadata"]["event_time"] = (
        "2026-06-16T10:00:00Z"
    )
    with gzip.open(output, "wt", encoding="utf-8") as handle:
        for event in [*original, later_version, conflicting_date]:
            handle.write(json.dumps(event) + "\n")
    checkpoint = json.loads(checkpoint_path.read_text())
    checkpoint["output_sha256"] = sha256_file(output)
    checkpoint["output_bytes"] = output.stat().st_size
    checkpoint = seal({key: value for key, value in checkpoint.items()
                       if key != "checkpoint_sha256"}, "checkpoint_sha256")
    checkpoint_path.write_text(json.dumps(checkpoint))

    frozen = consolidate_cloud_run(
        root, scratch, path, start=date(2026, 5, 1), end=date(2026, 6, 1)
    )
    assert frozen["source_event_rows"] == 6
    assert frozen["exclusions"]["conflicting_posted_dates_within_lifecycle"] == 1
    assert frozen["posting_count"] == 2
    _, postings = load_corpus(Path(frozen["corpus_path"]))
    assert any(row.source_metadata["observed_versions"] == 2 for row in postings)


def test_failed_processing_preserves_raw_and_never_marks_complete(tmp_path, monkeypatch):
    root, scratch, path, plan = synthetic_inputs(tmp_path)
    original = cloud.process_parquet
    monkeypatch.setattr(
        cloud, "process_parquet", lambda *args: (_ for _ in ()).throw(RuntimeError("stopped"))
    )
    with pytest.raises(RuntimeError, match="stopped"):
        run_files(root, scratch, path, max_files=1)
    assert not list((root / "runs").glob("*/checkpoints/*.json"))
    for entry in plan["files"]:
        assert sha256_file(root / "raw" / OPENJOB_REVISION / entry["path"]) == entry["sha256"]
    monkeypatch.setattr(cloud, "process_parquet", original)
    assert run_files(root, scratch, path, max_files=1)["newly_completed_files"] == 1


def test_corruption_budgets_and_low_scratch_space_fail_closed(tmp_path, monkeypatch):
    root, scratch, path, plan = synthetic_inputs(tmp_path)
    with pytest.raises(ValueError, match="budget"):
        run_files(root, scratch, path, max_total_bytes=1, max_run_bytes=1)
    with pytest.raises(ValueError, match="outside"):
        run_files(root, root / "scratch", path)
    original_disk = cloud.shutil.disk_usage
    monkeypatch.setattr(cloud.shutil, "disk_usage", lambda _: SimpleNamespace(free=1))
    with pytest.raises(ValueError, match="temporary disk"):
        run_files(root, scratch, path)
    monkeypatch.setattr(cloud.shutil, "disk_usage", original_disk)
    result = run_files(root, scratch, path, max_files=1)
    _, output, _ = checkpoint_paths(root, result["run_id"], plan["files"][0])
    output.write_bytes(b"corrupt")
    with pytest.raises(ValueError, match="corrupt"):
        run_files(root, scratch, path)
    altered = json.loads(path.read_text())
    altered["total_bytes"] += 1
    path.write_text(json.dumps(altered))
    with pytest.raises(ValueError, match="identity"):
        load_full_plan(path)


def test_package_allowlist_and_output_free_notebook(tmp_path):
    repository = tmp_path / "repo"
    backend = repository / "backend"
    source = backend / "src/skillgap/annotation"
    source.mkdir(parents=True)
    (backend / "pyproject.toml").write_text("[project]\nname='synthetic'\n")
    (backend / "uv.lock").write_text("version = 1\n")
    (source / "skill_taxonomy.json").write_text("{}")
    (source / "public_code.py").write_text("VALUE = 1\n")
    (source / "private.json").write_text('{"private": "do not bundle"}')
    (repository / ".env").write_text("SYNTHETIC_SECRET=excluded\n")
    result = build_package(repository, tmp_path / "output")
    with zipfile.ZipFile(result["runtime_zip"]) as archive:
        assert not any(".env" in name or "private.json" in name for name in archive.namelist())
    document = json.loads(Path(result["notebook"]).read_text())
    for index, cell in enumerate(document["cells"]):
        if cell["cell_type"] == "code":
            assert cell["outputs"] == [] and cell["execution_count"] is None
            compile(cell["source"], f"cell-{index}", "exec")
    assert result == build_package(repository, tmp_path / "output")
