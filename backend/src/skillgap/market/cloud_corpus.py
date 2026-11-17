"""Consolidate checksum-verified cloud event shards into unique job lifecycles."""

import gzip
import hashlib
import json
import sqlite3
import tempfile
from collections import Counter
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from skillgap.ingestion.manifest import sha256_file
from skillgap.market.cloud import (
    checked_copy,
    completed_checkpoint,
    load_full_plan,
    processing_config,
    write_json_once,
)
from skillgap.market.corpus import (
    OPENJOB_REPO,
    PostingRecord,
    digest_json,
    normalized_description,
    parse_timestamp,
)
from skillgap.market.geography import COUNTRY_NORMALIZATION_VERSION, normalize_supplier_country

CORPUS_VERSION = "openjob-cloud-lifecycle/v2"


def _month_bounds(start: date, end: date, active_as_of: str) -> None:
    if (
        start >= end
        or start.day != 1
        or end.day != 1
        or end > date.fromisoformat(active_as_of[:10]).replace(day=1)
    ):
        raise ValueError("Choose complete posting months before the active snapshot month")


def _validate_event(event: dict[str, Any]) -> tuple[PostingRecord, dict[str, Any]]:
    if event.get("schema_version") != "openjob-technical-event/v1":
        raise ValueError("Unsupported technical event schema")
    record = PostingRecord.model_validate(event["posting"])
    if (
        record.source != "openjobdata"
        or digest_json([OPENJOB_REPO, record.source_job_id]) != record.posting_key
        or hashlib.sha256(record.description_text.encode()).hexdigest() != record.text_sha256
    ):
        raise ValueError("Technical event source identity or text checksum mismatch")
    metadata = record.source_metadata
    if metadata.get("lifecycle_id") != record.source_job_id or not metadata.get("posting_id"):
        raise ValueError("Technical event lifecycle metadata mismatch")
    extraction = event["extraction"]
    for mention in extraction["mentions"]:
        if (
            record.description_text[mention["start_char"] : mention["end_char"]]
            != mention["surface"]
        ):
            raise ValueError("Technical event extraction span mismatch")
    return record, extraction


def _stage_event(
    db: sqlite3.Connection, event: dict[str, Any], entry: dict[str, Any],
    plan: dict[str, Any],
) -> None:
    record, _ = _validate_event(event)
    metadata = record.source_metadata
    if (
        metadata.get("file_path") != entry["path"]
        or metadata.get("file_sha256") != entry["sha256"]
        or metadata.get("plan_id") != plan["plan_id"]
        or metadata.get("revision") != plan["revision"]
    ):
        raise ValueError("Technical event source provenance mismatch")
    key = record.posting_key
    posted = record.posted_at.astimezone(UTC).isoformat()
    observed = (
        parse_timestamp(metadata.get("event_time"))
        or record.observed_at
        or record.posted_at
    ).astimezone(UTC).isoformat()
    rank = (observed, record.row_sha256)
    old = db.execute(
        "SELECT posted_at, rank_time, row_sha256, versions, date_conflict "
        "FROM candidates WHERE posting_key = ?",
        (key,),
    ).fetchone()
    body = json.dumps(event, sort_keys=True, ensure_ascii=False)
    if old is None:
        db.execute(
            "INSERT INTO candidates VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, 0)",
            (
                key,
                metadata["posting_id"],
                metadata.get("company_id") or "",
                metadata.get("lifecycle_quality") or "legacy_unresolved",
                posted,
                record.role_family,
                record.country,
                observed,
                record.row_sha256,
                record.text_sha256,
                body,
            ),
        )
        return
    old_posted, old_time, old_sha, versions, conflict = old
    choose_new = rank < (old_time, old_sha)
    db.execute(
        "UPDATE candidates SET versions = ?, date_conflict = ?, "
        "posting_id = CASE WHEN ? THEN ? ELSE posting_id END, "
        "company_id = CASE WHEN ? THEN ? ELSE company_id END, "
        "lifecycle_quality = CASE WHEN ? THEN ? ELSE lifecycle_quality END, "
        "posted_at = CASE WHEN ? THEN ? ELSE posted_at END, "
        "role_family = CASE WHEN ? THEN ? ELSE role_family END, "
        "country = CASE WHEN ? THEN ? ELSE country END, "
        "rank_time = CASE WHEN ? THEN ? ELSE rank_time END, "
        "row_sha256 = CASE WHEN ? THEN ? ELSE row_sha256 END, "
        "text_sha256 = CASE WHEN ? THEN ? ELSE text_sha256 END, "
        "body = CASE WHEN ? THEN ? ELSE body END WHERE posting_key = ?",
        (
            versions + 1,
            int(bool(conflict) or posted != old_posted),
            int(choose_new), metadata["posting_id"],
            int(choose_new), metadata.get("company_id") or "",
            int(choose_new), metadata.get("lifecycle_quality") or "legacy_unresolved",
            int(choose_new), posted,
            int(choose_new), record.role_family,
            int(choose_new), record.country,
            int(choose_new), observed,
            int(choose_new), record.row_sha256,
            int(choose_new), record.text_sha256,
            int(choose_new), body,
            key,
        ),
    )


def _stage_files(
    db: sqlite3.Connection,
    files: list[tuple[dict[str, Any], dict[str, Any], Path]],
    plan: dict[str, Any],
) -> int:
    db.execute(
        "CREATE TABLE candidates (posting_key TEXT PRIMARY KEY, posting_id TEXT NOT NULL, "
        "company_id TEXT NOT NULL, lifecycle_quality TEXT NOT NULL, posted_at TEXT NOT NULL, "
        "role_family TEXT NOT NULL, country TEXT, rank_time TEXT NOT NULL, "
        "row_sha256 TEXT NOT NULL, text_sha256 TEXT NOT NULL, body TEXT NOT NULL, "
        "versions INTEGER NOT NULL, date_conflict INTEGER NOT NULL)"
    )
    db.execute("CREATE INDEX candidate_posting_id ON candidates (posting_id)")
    count = 0
    for entry, _, path in files:
        with gzip.open(path, "rt", encoding="utf-8") as source:
            for line in source:
                if not line.strip():
                    continue
                _stage_event(db, json.loads(line), entry, plan)
                count += 1
                if count % 1000 == 0:
                    db.commit()
    db.commit()
    return count


def _export(
    db: sqlite3.Connection, postings_path: Path, extractions_path: Path,
    start: date, end: date,
) -> dict[str, Any]:
    db.execute("CREATE TABLE seen_text (duplicate_key TEXT PRIMARY KEY, posting_id TEXT NOT NULL)")
    excluded: Counter[str] = Counter()
    by_month: Counter[str] = Counter()
    by_role: Counter[str] = Counter()
    by_country: Counter[str] = Counter()
    geography_quality: Counter[str] = Counter()
    postings = mentions = 0
    with (
        postings_path.open("w", encoding="utf-8") as posting_output,
        extractions_path.open("wb") as raw_output,
        gzip.GzipFile(fileobj=raw_output, filename="", mode="wb", mtime=0) as evidence_output,
    ):
        rows = db.execute(
            "SELECT posting_key, posting_id, company_id, lifecycle_quality, posted_at, "
            "text_sha256, body, versions, date_conflict FROM candidates "
            "ORDER BY posted_at, posting_key"
        )
        for (
            key, posting_id, company_id, quality, posted,
            text_sha, body, versions, conflict,
        ) in rows:
            if conflict:
                excluded["conflicting_posted_dates_within_lifecycle"] += 1
                continue
            if not start <= date.fromisoformat(posted[:10]) < end:
                excluded["outside_posting_period"] += 1
                continue
            if quality != "explicit" and db.execute(
                "SELECT 1 FROM candidates WHERE posting_id = ? "
                "AND lifecycle_quality = 'explicit' LIMIT 1", (posting_id,)
            ).fetchone():
                excluded["legacy_row_shadowed_by_explicit_lifecycle"] += 1
                continue
            event = json.loads(body)
            record, extraction = _validate_event(event)
            description_hash = hashlib.sha256(
                normalized_description(record.description_text).encode()
            ).hexdigest()
            duplicate_key = digest_json([company_id or posting_id, description_hash])
            prior = db.execute(
                "SELECT posting_id FROM seen_text WHERE duplicate_key = ?", (duplicate_key,)
            ).fetchone()
            if prior and prior[0] != posting_id:
                excluded["same_company_exact_text_duplicate"] += 1
                continue
            db.execute(
                "INSERT OR IGNORE INTO seen_text VALUES (?, ?)", (duplicate_key, posting_id)
            )
            if record.text_sha256 != text_sha or record.posting_key != key:
                raise ValueError("Selected technical event changed during consolidation")
            raw_country = record.country
            record.country, record.country_basis = normalize_supplier_country(raw_country)
            record.source_metadata["supplier_country_raw"] = raw_country
            geography_quality[record.country_basis] += 1
            record.source_metadata.update(
                deduplication_status="unique_lifecycle",
                observed_versions=versions,
                selection_rule="earliest_observed_usable_version",
            )
            posting_output.write(record.model_dump_json() + "\n")
            evidence_output.write(
                (json.dumps({"posting_key": key, "extraction": extraction},
                            sort_keys=True, ensure_ascii=False) + "\n").encode()
            )
            postings += 1
            mentions += len(extraction["mentions"])
            by_month[record.posted_at.strftime("%Y-%m")] += 1
            by_role[record.role_family] += 1
            by_country[record.country or "Unknown"] += 1
    return {
        "posting_count": postings,
        "mention_count": mentions,
        "by_month": dict(sorted(by_month.items())),
        "by_role": dict(sorted(by_role.items())),
        "by_country": dict(sorted(by_country.items())),
        "geography_quality": dict(sorted(geography_quality.items())),
        "exclusions": dict(sorted(excluded.items())),
    }


def consolidate_cloud_run(
    drive_root: Path, scratch_root: Path, plan_path: Path, *,
    start: date, end: date, allow_partial: bool = False,
) -> dict[str, Any]:
    """Freeze one job lifecycle per posting from completed, validated shards.

    A partial result is marked as a pilot and cannot be imported for public trends.
    Full results require every file in the pinned plan to have a valid checkpoint.
    """
    plan = load_full_plan(plan_path)
    _month_bounds(start, end, plan["active_as_of"])
    run_id = digest_json([plan["plan_id"], processing_config()])
    base = drive_root / "runs" / run_id
    config_path = base / "config.json"
    if not config_path.exists():
        raise ValueError("No acquisition run found for this plan and worker version")
    if json.loads(config_path.read_text()) != {
        "run_id": run_id, "plan_id": plan["plan_id"], **processing_config()
    }:
        raise ValueError("Acquisition run configuration mismatch")
    completed: list[tuple[dict[str, Any], dict[str, Any], Path]] = []
    for entry in plan["files"]:
        checkpoint = completed_checkpoint(drive_root, run_id, entry)
        if checkpoint is not None:
            file_id = digest_json([entry["path"], entry["sha256"]])
            completed.append((entry, checkpoint, base / "events" / f"{file_id}.jsonl.gz"))
    if len(completed) != len(plan["files"]) and not allow_partial:
        raise ValueError(
            f"Full corpus requires {len(plan['files'])} completed files; "
            f"found {len(completed)}. Use allow_partial only for an evaluation pilot."
        )
    if not completed:
        raise ValueError("No completed event shards")
    scratch_root = scratch_root.resolve()
    if scratch_root == drive_root.resolve() or drive_root.resolve() in scratch_root.parents:
        raise ValueError("Consolidation scratch must be outside Drive")
    scratch_root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="openjob-consolidate-", dir=scratch_root) as temp:
        work = Path(temp)
        with sqlite3.connect(work / "stage.sqlite") as db:
            event_rows = _stage_files(db, completed, plan)
            result = _export(db, work / "postings.jsonl", work / "extractions.jsonl.gz", start, end)
        if result["posting_count"] == 0:
            raise ValueError("No eligible postings in the selected complete months")
        inputs = {entry["path"]: checkpoint["checkpoint_sha256"]
                  for entry, checkpoint, _ in completed}
        postings_sha256 = sha256_file(work / "postings.jsonl")
        identity = {
            "postings_sha256": postings_sha256,
            "archive_sha256": digest_json(inputs),
            "parameters": {
                "start": start.isoformat(), "end_exclusive": end.isoformat(),
                "source": "openjobdata", "revision": plan["revision"],
                "plan_id": plan["plan_id"], "run_id": run_id,
                "consolidation_version": CORPUS_VERSION,
                "country_normalization_version": COUNTRY_NORMALIZATION_VERSION,
                "source_complete": len(completed) == len(plan["files"]),
            },
        }
        corpus_id = digest_json(identity)
        target = drive_root / "corpora" / corpus_id
        manifest = {
            **identity,
            "corpus_id": corpus_id,
            "created_at": datetime.now(UTC).isoformat(),
            "source_url": f"https://huggingface.co/datasets/{OPENJOB_REPO}",
            "source_version": plan["revision"],
            "license_label": "Apache-2.0; source terms also apply",
            "source_complete": len(completed) == len(plan["files"]),
            "completed_source_files": len(completed),
            "planned_source_files": len(plan["files"]),
            "source_event_rows": event_rows,
            "extractions_sha256": sha256_file(work / "extractions.jsonl.gz"),
            "geography_basis": (
                "Supplier-reported country, exact ISO 3166-1 name or reviewed alias; "
                "unrecognized and ambiguous values are Unknown. Actual job location unverified."
            ),
            "counting_unit": "unique observed posting lifecycle",
            "scope": plan["scope"],
            "limitations": [
                "OpenJobData-observed jobs are not a global labour-market census.",
                "Legacy reopen lifecycles are unresolved and counted once.",
                "Earliest observed usable text may differ from original posting text.",
                "Exact same-company text deduplication may merge distinct vacancies.",
                "Title eligibility and supplier geography require independent evaluation.",
                "Extracted mentions are not automatically required skills.",
                *([] if len(completed) == len(plan["files"]) else
                  ["Partial source inventory: evaluation pilot only; no market percentages."]),
            ],
            **result,
        }
        checked_copy(work / "postings.jsonl", target / "postings.jsonl",
                     postings_sha256)
        checked_copy(work / "extractions.jsonl.gz", target / "extractions.jsonl.gz",
                     manifest["extractions_sha256"])
        if (target / "manifest.json").exists():
            previous = json.loads((target / "manifest.json").read_text())
            manifest["created_at"] = previous["created_at"]
        write_json_once(target / "manifest.json", manifest)
        return {
            "corpus_path": str(target), "corpus_id": corpus_id,
            "source_complete": manifest["source_complete"],
            "completed_source_files": len(completed),
            "planned_source_files": len(plan["files"]),
            "source_event_rows": event_rows,
            "posting_count": result["posting_count"],
            "mention_count": result["mention_count"],
            "by_month": result["by_month"],
            "exclusions": result["exclusions"],
        }
