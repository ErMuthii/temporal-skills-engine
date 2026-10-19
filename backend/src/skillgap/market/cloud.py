"""Full inventory acquisition and restartable file-sized Colab processing.

Drive stores immutable raw/derived files, not the application's database. Outputs
are technical event records, NOT a globally deduplicated market denominator.
"""

import gzip
import hashlib
import inspect
import json
import shutil
import tempfile
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from skillgap.annotation import suggestions, taxonomy
from skillgap.extraction import engine as extraction_engine
from skillgap.ingestion.manifest import sha256_file
from skillgap.market import corpus, openjob
from skillgap.market.corpus import OPENJOB_REPO, OPENJOB_REVISION, PostingRecord, digest_json
from skillgap.market.openjob import adapt_row, scalar, schema_family
from skillgap.market.openjob_sources import repository_url, safe_path
from skillgap.market.sources import download

CLOUD_PLAN_VERSION = "openjob-full-inventory/v1"
WORKER_VERSION = "openjob-cloud-worker/v1"


def seal(value: dict[str, Any], field: str) -> dict[str, Any]:
    return {**value, field: digest_json(value)}


def build_full_plan(metadata: dict[str, Any], manifest: dict[str, Any]) -> dict[str, Any]:
    if metadata.get("sha") != OPENJOB_REVISION:
        raise ValueError("Repository metadata revision mismatch")
    inventory = {row["rfilename"]: row for row in metadata["siblings"]}
    current = {item["path"]: item for item in manifest["active"]["full"]["shards"].values()}
    selected = sorted(
        set(current)
        | {
            path
            for path in inventory
            if path.endswith(".parquet")
            and path.startswith(("data/changes/full/", "data/closed/full/"))
        }
    )
    if not current or not selected:
        raise ValueError("No full files in manifest/inventory")
    files: list[dict[str, Any]] = []
    for path in selected:
        safe_path(path)
        info = inventory.get(path, {})
        sha = info.get("lfs", {}).get("sha256")
        size = info.get("size")
        if not isinstance(size, int) or size <= 0 or not isinstance(sha, str) or len(sha) != 64:
            raise ValueError(f"Missing file size/SHA256: {path}")
        if path in current and (sha != current[path]["sha256"] or size != current[path]["bytes"]):
            raise ValueError("Active manifest and inventory disagree")
        kind = path.split("/")[1]
        day = next((part[5:] for part in path.split("/") if part.startswith("date=")), None)
        files.append(
            {
                "path": path,
                "sha256": sha,
                "bytes": size,
                "kind": kind,
                "variant": "full",
                "partition_date": day,
            }
        )
    return {
        "version": CLOUD_PLAN_VERSION,
        "repository": OPENJOB_REPO,
        "revision": OPENJOB_REVISION,
        "active_as_of": manifest["active"]["as_of"],
        "files": files,
        "file_counts": dict(Counter(item["kind"] for item in files)),
        "total_bytes": sum(item["bytes"] for item in files),
        "largest_file_bytes": max(item["bytes"] for item in files),
        "scope": "All manifest active full shards and all full "
        "change/closure files at this revision",
        "limitations": [
            "Complete repository acquisition is not a global labour-market census.",
            "Raw events repeat job identities; no event-row skill percentages.",
            "Legacy insert/update/reopen semantics remain unresolved.",
        ],
    }


def write_json_once(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        if json.loads(path.read_text()) != value:
            raise ValueError(f"Existing immutable artifact differs: {path}")
        return
    temporary = path.with_suffix(path.suffix + ".uploading")
    temporary.write_text(json.dumps(value, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    if json.loads(temporary.read_text()) != value:
        raise ValueError("JSON artifact readback failed")
    temporary.replace(path)


def prepare_full_plan(drive_root: Path) -> Path:
    cache = drive_root / "metadata" / OPENJOB_REVISION
    metadata_path = cache / "repository.json"
    manifest_path = cache / "current.json"
    download(
        f"https://huggingface.co/api/datasets/{OPENJOB_REPO}/revision/"
        f"{OPENJOB_REVISION}?blobs=true",
        metadata_path,
        10_000_000,
    )
    download(repository_url("data/manifests/current.json"), manifest_path, 2_000_000)
    plan = build_full_plan(
        json.loads(metadata_path.read_text()), json.loads(manifest_path.read_text())
    )
    plan.update(
        metadata_sha256=sha256_file(metadata_path),
        current_manifest_sha256=sha256_file(manifest_path),
    )
    plan = seal(plan, "plan_id")
    target = drive_root / "plans" / f"full-{plan['plan_id']}.json"
    write_json_once(target, plan)
    return target


def load_full_plan(path: Path) -> dict[str, Any]:
    value: dict[str, Any] = json.loads(path.read_text())
    identity = {key: item for key, item in value.items() if key != "plan_id"}
    if (
        value.get("version") != CLOUD_PLAN_VERSION
        or value.get("revision") != OPENJOB_REVISION
        or value.get("repository") != OPENJOB_REPO
        or digest_json(identity) != value.get("plan_id")
    ):
        raise ValueError("Full acquisition plan identity mismatch")
    paths: set[str] = set()
    for entry in value["files"]:
        path_value = safe_path(entry["path"])
        if (
            path_value in paths
            or entry["variant"] != "full"
            or entry["bytes"] <= 0
            or not path_value.startswith(f"data/{entry['kind']}/full/")
        ):
            raise ValueError("Invalid or duplicate acquisition entry")
        paths.add(path_value)
    if not paths or value["total_bytes"] != sum(item["bytes"] for item in value["files"]):
        raise ValueError("Invalid acquisition byte total")
    return value


def processing_config() -> dict[str, Any]:
    modules = (openjob, corpus, extraction_engine, suggestions, taxonomy)
    return {
        "worker_version": WORKER_VERSION,
        "worker_sha256": sha256_file(Path(__file__)),
        "pipeline_code": {
            module.__name__: sha256_file(Path(inspect.getfile(module))) for module in modules
        },
        "method": "dictionary",
        "threshold": 0.4,
        "taxonomy_version": taxonomy.TAXONOMY_VERSION,
        "taxonomy_sha256": digest_json(taxonomy.VOCABULARY.model_dump(mode="json")),
        "eligibility": "existing conservative explicit-title rules; "
        "not exhaustive tech classification",
        "counting_unit": "technical event/snapshot row; global deduplication still required",
    }


def checked_copy(source: Path, destination: Path, expected_hash: str) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        if sha256_file(destination) != expected_hash:
            raise ValueError(f"Existing artifact checksum mismatch: {destination}")
        return
    temporary = destination.with_suffix(destination.suffix + ".uploading")
    shutil.copyfile(source, temporary)
    if sha256_file(temporary) != expected_hash:
        raise ValueError("Copied artifact checksum mismatch")
    temporary.replace(destination)


def record_from_row(
    row: openjob.OpenJobRow, entry: dict[str, Any], plan: dict[str, Any]
) -> PostingRecord:
    assert row.posted_at is not None and row.family is not None
    return PostingRecord(
        posting_key=digest_json([OPENJOB_REPO, row.lifecycle_id]),
        source="openjobdata",
        source_job_id=row.lifecycle_id,
        source_url=row.source_url,
        title=row.title,
        company="",
        description_text=row.description,
        text_sha256=hashlib.sha256(row.description.encode()).hexdigest(),
        row_sha256=row.raw_sha256,
        posted_at=row.posted_at,
        observed_at=row.observed_at,
        country=row.country,
        role_family=row.family,
        source_metadata={
            "repository": OPENJOB_REPO,
            "revision": plan["revision"],
            "plan_id": plan["plan_id"],
            "file_path": entry["path"],
            "file_sha256": entry["sha256"],
            "partition_date": entry["partition_date"],
            "company_id": row.company_id,
            "posting_id": row.posting_id,
            "lifecycle_id": row.lifecycle_id,
            "lifecycle_quality": row.lifecycle_quality,
            "event_type": row.event_type,
            "event_time": row.event_time,
            "closed_at": row.closed_at,
            "record_quality": row.record_quality,
            "description_field": row.description_field,
            "schema_version": row.schema_version,
            "source_dates": row.source_dates,
            "provider": row.provider,
            "source_issues": row.issues,
            "acquisition_mode": "full_inventory",
            "deduplication_status": "pending_global_consolidation",
        },
    )


def process_parquet(
    source: Path, output: Path, entry: dict[str, Any], plan: dict[str, Any]
) -> dict[str, Any]:
    import pyarrow.parquet as pq  # type: ignore[import-untyped]

    parquet = pq.ParquetFile(source)
    columns = set(parquet.schema_arrow.names)
    schema_family(columns, set())
    counts: Counter[str] = Counter()
    rejections: Counter[str] = Counter()
    roles: Counter[str] = Counter()
    dates: Counter[str] = Counter()
    skills: set[str] = set()
    cache: dict[str, dict[str, Any]] = {}
    output.parent.mkdir(parents=True, exist_ok=True)
    with (
        output.open("wb") as raw_output,
        gzip.GzipFile(fileobj=raw_output, filename="", mode="wb", mtime=0) as compressed,
    ):
        for batch in parquet.iter_batches(batch_size=128):
            rows = batch.to_pylist()
            schema_family(
                columns,
                {scalar(row["schema_version"]) for row in rows if row.get("schema_version")},
            )
            for raw in rows:
                counts["source_rows"] += 1
                title = scalar(raw.get("title"))
                # Skip expensive HTML/JSON parsing for explicit out-of-scope titles.
                if title and corpus.role_family(title) is None:
                    rejections["title_not_explicit_technical_role"] += 1
                    continue
                row = adapt_row(raw, entry, plan)
                counts["technical_title_rows"] += row.family is not None
                reason = row.rejection()
                if reason:
                    rejections[reason] += 1
                    continue
                record = record_from_row(row, entry, plan)
                result = cache.get(record.text_sha256)
                if result is None:
                    result = extraction_engine.extract(
                        record.description_text, "dictionary"
                    ).model_dump(mode="json", exclude={"latency_ms"})
                    if len(cache) >= 2000:
                        cache.clear()
                    cache[record.text_sha256] = result
                for mention in result["mentions"]:
                    if (
                        record.description_text[mention["start_char"] : mention["end_char"]]
                        != mention["surface"]
                    ):
                        raise ValueError("Extraction span does not match source text")
                    if mention["skill_id"]:
                        skills.add(mention["skill_id"])
                item = {
                    "schema_version": "openjob-technical-event/v1",
                    "posting": record.model_dump(mode="json"),
                    "extraction": result,
                }
                compressed.write(
                    (json.dumps(item, sort_keys=True, ensure_ascii=False) + "\n").encode()
                )
                counts["technical_event_rows"] += 1
                counts["zero_skill_event_rows"] += not result["mentions"]
                counts["skill_mentions"] += len(result["mentions"])
                roles[record.role_family] += 1
                dates[record.posted_at.strftime("%Y-%m")] += 1
    return {
        "counts": dict(counts),
        "rejections": dict(rejections),
        "by_role": dict(roles),
        "posted_months": dict(sorted(dates.items())),
        "mapped_skill_ids": sorted(skills),
        "schema_columns": sorted(columns),
    }


def checkpoint_paths(
    drive_root: Path, run_id: str, entry: dict[str, Any]
) -> tuple[Path, Path, Path]:
    file_id = digest_json([entry["path"], entry["sha256"]])
    base = drive_root / "runs" / run_id
    raw = drive_root / "raw" / OPENJOB_REVISION / safe_path(entry["path"])
    return raw, base / "events" / f"{file_id}.jsonl.gz", base / "checkpoints" / f"{file_id}.json"


def completed_checkpoint(
    drive_root: Path, run_id: str, entry: dict[str, Any], *, verify_raw: bool = False
) -> dict[str, Any] | None:
    raw_path, output_path, checkpoint_path = checkpoint_paths(drive_root, run_id, entry)
    if not checkpoint_path.exists():
        return None
    value: dict[str, Any] = json.loads(checkpoint_path.read_text())
    identity = {key: item for key, item in value.items() if key != "checkpoint_sha256"}
    if (
        digest_json(identity) != value.get("checkpoint_sha256")
        or value.get("run_id") != run_id
        or value.get("input") != entry
        or value.get("state") != "complete"
    ):
        raise ValueError("Checkpoint identity mismatch; existing artifacts were not replaced")
    # A runtime can stop before Drive finishes syncing. Missing files are rebuilt
    # deterministically; existing corrupt files are never overwritten silently.
    if not raw_path.exists() or not output_path.exists():
        return None
    if (
        raw_path.stat().st_size != entry["bytes"]
        or output_path.stat().st_size != value["output_bytes"]
        or sha256_file(output_path) != value["output_sha256"]
    ):
        raise ValueError(
            "Completed artifact missing/corrupt; do not silently count it as processed"
        )
    if verify_raw and sha256_file(raw_path) != entry["sha256"]:
        raise ValueError("Archived raw file checksum mismatch")
    return value


def run_files(
    drive_root: Path,
    scratch_root: Path,
    plan_path: Path,
    *,
    max_files: int = 2,
    max_run_bytes: int = 2_000_000_000,
    max_total_bytes: int = 60_000_000_000,
    verify_raw: bool = False,
) -> dict[str, Any]:
    plan = load_full_plan(plan_path)
    if not 1 <= max_files <= 438 or not 0 < max_run_bytes <= max_total_bytes <= 100_000_000_000:
        raise ValueError("Invalid explicit acquisition bounds")
    if plan["total_bytes"] > max_total_bytes:
        raise ValueError("Pinned acquisition exceeds the authorized total byte budget")
    drive_root, scratch_root = drive_root.resolve(), scratch_root.resolve()
    if drive_root == scratch_root or drive_root in scratch_root.parents:
        raise ValueError("Scratch storage must be outside the persistent Drive project folder")
    scratch_root.mkdir(parents=True, exist_ok=True)
    config = processing_config()
    run_id = digest_json([plan["plan_id"], config])
    base = drive_root / "runs" / run_id
    write_json_once(base / "config.json", {"run_id": run_id, "plan_id": plan["plan_id"], **config})
    processed = skipped = run_bytes = 0
    totals: Counter[str] = Counter()
    for index, entry in enumerate(plan["files"], 1):
        complete = completed_checkpoint(drive_root, run_id, entry, verify_raw=verify_raw)
        if complete:
            skipped += 1
            totals.update(complete["counts"])
            continue
        if not processed and entry["bytes"] > max_run_bytes:
            raise ValueError("Per-run byte budget is smaller than the next pending file")
        if processed >= max_files or run_bytes + entry["bytes"] > max_run_bytes:
            break
        if shutil.disk_usage(scratch_root).free < 3 * entry["bytes"] + 1_000_000_000:
            raise ValueError(
                "Insufficient temporary disk for the next file; no bulk download attempted"
            )
        archived, remote_output, checkpoint = checkpoint_paths(drive_root, run_id, entry)
        old_checkpoint = json.loads(checkpoint.read_text()) if checkpoint.exists() else None
        print(f"File {index}/{len(plan['files'])}: {entry['path']}", flush=True)
        with tempfile.TemporaryDirectory(prefix="openjob-part-", dir=scratch_root) as temporary:
            work = Path(temporary)
            local_source = work / "source.parquet"
            if archived.exists():
                checked_copy(archived, local_source, entry["sha256"])
            else:
                download(
                    repository_url(entry["path"], plan["revision"]), local_source, entry["bytes"]
                )
            if (
                local_source.stat().st_size != entry["bytes"]
                or sha256_file(local_source) != entry["sha256"]
            ):
                raise ValueError("Raw source size/checksum mismatch")
            checked_copy(local_source, archived, entry["sha256"])
            local_output = work / "events.jsonl.gz"
            result = process_parquet(local_source, local_output, entry, plan)
            output_hash = sha256_file(local_output)
            checked_copy(local_output, remote_output, output_hash)
            record = seal(
                {
                    "state": "complete",
                    "run_id": run_id,
                    "plan_id": plan["plan_id"],
                    "completed_at": (
                        old_checkpoint["completed_at"]
                        if old_checkpoint
                        else datetime.now(UTC).isoformat()
                    ),
                    "input": entry,
                    "output_sha256": output_hash,
                    "output_bytes": local_output.stat().st_size,
                    **result,
                },
                "checkpoint_sha256",
            )
            write_json_once(checkpoint, record)
            totals.update(result["counts"])
        processed += 1
        run_bytes += entry["bytes"]
        print(
            f"Committed {result['counts'].get('technical_event_rows', 0)} technical event rows",
            flush=True,
        )
    return {
        "run_id": run_id,
        "plan_id": plan["plan_id"],
        "run_path": str(base),
        "total_files": len(plan["files"]),
        "newly_completed_files": processed,
        "previously_completed_files": skipped,
        "complete": skipped + processed == len(plan["files"]),
        "bytes_processed_this_run": run_bytes,
        "counts_in_visited_files": dict(totals),
        "counting_warning": "Event rows are not unique jobs; "
        "global consolidation required before trends",
    }
