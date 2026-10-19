"""Independent, bounded audit of technical-title eligibility on raw source rows."""

import hashlib
import json
import re
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Any

from skillgap.ingestion.manifest import sha256_file
from skillgap.market.cloud import (
    completed_checkpoint,
    load_full_plan,
    processing_config,
    write_json_once,
)
from skillgap.market.corpus import digest_json
from skillgap.market.openjob import adapt_row, schema_family, valid_url

ELIGIBILITY_REVIEW_VERSION = "openjob-title-eligibility-review/v1"
TECH_HINT = re.compile(
    r"\b(?:software|developer|programmer|data|cloud|devops|cybersecurity|"
    r"machine learning|database|python|javascript|kubernetes|networking)\b",
    re.IGNORECASE,
)
STRATA = ("accepted", "rejected_tech_hint", "rejected_random")


def _priority(seed: str, key: str) -> int:
    return int(hashlib.sha256(f"{seed}:{key}".encode()).hexdigest(), 16)


def _offer(pool: dict[str, dict[str, Any]], row: dict[str, Any], seed: str, cap: int) -> None:
    key = row["posting_key"]
    if key in pool:
        if (row["event_time"], row["source_row_sha256"]) < (
            pool[key]["event_time"], pool[key]["source_row_sha256"]
        ):
            pool[key] = row
        return
    if len(pool) < cap:
        pool[key] = row
        return
    worst = max(pool, key=lambda item: (_priority(seed, item), item))
    if (_priority(seed, key), key) < (_priority(seed, worst), worst):
        del pool[worst]
        pool[key] = row


def _eligible_without_title(row: Any, start: date, end: date) -> bool:
    return bool(
        row.posting_id
        and row.usable_text
        and row.posted_at is not None
        and start <= row.posted_at.date() < end
        and valid_url(row.source_url)
        and "lifecycle_mismatch" not in row.issues
        and "unknown_event_type" not in row.issues
    )


def _selected_files(
    plan: dict[str, Any], completed: dict[str, dict[str, Any]],
    seed: str, max_files: int, max_input_bytes: int,
) -> list[dict[str, Any]]:
    ranked = sorted(
        (entry for entry in plan["files"] if entry["path"] in completed),
        key=lambda entry: (_priority(seed, entry["path"]), entry["path"]),
    )
    selected: list[dict[str, Any]] = []
    used = 0
    for kind in ("active", "changes", "closed"):
        if len(selected) >= max_files:
            break
        choice = next(
            (entry for entry in ranked if entry["kind"] == kind
             and used + entry["bytes"] <= max_input_bytes), None
        )
        if choice is not None:
            selected.append(choice)
            used += choice["bytes"]
    for entry in ranked:
        if len(selected) >= max_files:
            break
        if entry not in selected and used + entry["bytes"] <= max_input_bytes:
            selected.append(entry)
            used += entry["bytes"]
    if not selected:
        raise ValueError("No verified source files fit the eligibility audit byte budget")
    return selected


def create_eligibility_sample(
    drive_root: Path, plan_path: Path, *, start: date, end: date,
    count: int = 36, max_files: int = 9, max_input_bytes: int = 2_000_000_000,
    seed: str = "independent-eligibility-v1", allow_partial: bool = False,
    exclude_sample_dir: Path | None = None,
) -> dict[str, Any]:
    """Sample accepted, hard-negative and random-negative rows without training leakage."""
    if (
        start >= end or start.day != 1 or end.day != 1 or not 3 <= count <= 96
        or not 1 <= max_files <= 30 or max_input_bytes <= 0 or not seed.strip()
    ):
        raise ValueError("Invalid bounded eligibility sample parameters")
    plan = load_full_plan(plan_path)
    if end > date.fromisoformat(plan["active_as_of"][:10]).replace(day=1):
        raise ValueError("Eligibility audit requires complete posting months")
    run_id = digest_json([plan["plan_id"], processing_config()])
    completed = {
        entry["path"]: checkpoint
        for entry in plan["files"]
        if (checkpoint := completed_checkpoint(drive_root, run_id, entry)) is not None
    }
    source_complete = len(completed) == len(plan["files"])
    if not source_complete and not allow_partial:
        raise ValueError("Final eligibility audit requires every planned source checkpoint")
    excluded_keys: set[str] = set()
    excluded_sample_id: str | None = None
    if exclude_sample_dir is not None:
        excluded_manifest = json.loads((exclude_sample_dir / "manifest.json").read_text())
        excluded_path = exclude_sample_dir / "sample.jsonl"
        if sha256_file(excluded_path) != excluded_manifest.get("sample_sha256"):
            raise ValueError("Excluded sample checksum mismatch")
        if excluded_manifest.get("plan_id") != plan["plan_id"]:
            raise ValueError("Excluded sample belongs to a different source plan")
        excluded_sample_id = excluded_manifest["sample_id"]
        excluded_keys = {
            json.loads(line)["posting_key"] for line in excluded_path.read_text().split("\n")
            if line.strip()
        }
    selected = _selected_files(plan, completed, seed, max_files, max_input_bytes)
    pools: dict[str, dict[str, dict[str, Any]]] = {name: {} for name in STRATA}
    populations: Counter[str] = Counter()
    cap = max(30, count * 5)
    import pyarrow.parquet as pq  # type: ignore[import-untyped]

    for entry in selected:
        source = drive_root / "raw" / plan["revision"] / entry["path"]
        if not source.is_file() or source.stat().st_size != entry["bytes"]:
            raise ValueError("Selected raw archive missing or wrong size")
        if sha256_file(source) != entry["sha256"]:
            raise ValueError("Selected raw archive checksum mismatch")
        parquet = pq.ParquetFile(source)
        columns = set(parquet.schema_arrow.names)
        schema_family(columns, set())
        for batch in parquet.iter_batches(batch_size=128):
            values = batch.to_pylist()
            schema_family(columns, {
                str(value["schema_version"]) for value in values
                if value.get("schema_version")
            })
            for raw in values:
                row = adapt_row(raw, entry, plan)
                if not _eligible_without_title(row, start, end):
                    continue
                assert row.posted_at is not None
                posting_key = digest_json([plan["repository"], row.lifecycle_id])
                if posting_key in excluded_keys:
                    continue
                if row.family:
                    stratum = "accepted"
                elif TECH_HINT.search(row.title + " " + row.description[:500]):
                    stratum = "rejected_tech_hint"
                else:
                    stratum = "rejected_random"
                populations[stratum] += 1
                record = {
                    "posting_key": posting_key,
                    "title": row.title,
                    "description_text": row.description,
                    "posted_at": row.posted_at.isoformat(),
                    "predicted_role_family": row.family,
                    "stratum": stratum,
                    "source_row_sha256": row.raw_sha256,
                    "source_file_path": entry["path"],
                    "source_file_sha256": entry["sha256"],
                    "event_time": (row.event_time or row.observed_at or row.posted_at).isoformat(),
                }
                _offer(pools[stratum], record, seed, cap)
    selected_rows: dict[str, dict[str, Any]] = {}
    quota = count // len(STRATA)
    for stratum in STRATA:
        ranked = sorted(pools[stratum].values(), key=lambda row: (
            _priority(seed, row["posting_key"]), row["posting_key"]
        ))
        for selected_row in ranked:
            if sum(item["stratum"] == stratum for item in selected_rows.values()) >= quota:
                break
            selected_rows.setdefault(selected_row["posting_key"], selected_row)
    leftovers = sorted(
        (row for pool in pools.values() for row in pool.values()),
        key=lambda row: (_priority(seed, row["posting_key"]), row["posting_key"]),
    )
    for selected_row in leftovers:
        if len(selected_rows) >= count:
            break
        selected_rows.setdefault(selected_row["posting_key"], selected_row)
    if len(selected_rows) < min(3, count):
        raise ValueError("Too few usable source rows for an eligibility audit")
    rows = [selected_rows[key] for key in sorted(selected_rows)]
    identity = [ELIGIBILITY_REVIEW_VERSION, plan["plan_id"], run_id, seed]
    if excluded_sample_id is not None:
        identity.append(excluded_sample_id)
    identity.extend([
        [entry["path"] for entry in selected],
        [(row["posting_key"], row["source_row_sha256"]) for row in rows],
    ])
    sample_id = digest_json(identity)
    output = drive_root / "evaluations" / "eligibility" / sample_id
    sample_text = "".join(
        json.dumps(row, sort_keys=True, ensure_ascii=False) + "\n" for row in rows
    )
    template_text = "".join(
        json.dumps({"posting_key": row["posting_key"], "technical_role": None},
                   sort_keys=True) + "\n" for row in rows
    )
    output.mkdir(parents=True, exist_ok=True)
    for name, content in (("sample.jsonl", sample_text),
                          ("review-template.jsonl", template_text)):
        target = output / name
        if target.exists() and target.read_text() != content:
            raise ValueError("Existing eligibility sample differs")
        if not target.exists():
            target.write_text(content)
    manifest = {
        "version": ELIGIBILITY_REVIEW_VERSION,
        "sample_id": sample_id,
        "plan_id": plan["plan_id"],
        "run_id": run_id,
        "source_complete": source_complete,
        "selected_files": [entry["path"] for entry in selected],
        "selected_source_bytes": sum(entry["bytes"] for entry in selected),
        "source_population_by_stratum_in_selected_files": dict(populations),
        "sample_count": len(rows),
        "sample_by_stratum": dict(Counter(row["stratum"] for row in rows)),
        "sample_sha256": sha256_file(output / "sample.jsonl"),
        "review_template_sha256": sha256_file(output / "review-template.jsonl"),
        "instruction": (
            "Independently decide if each role is a technology job from title and description. "
            "Do not use these held-out rows to tune the title rules."
        ),
        "limitation": (
            "Stratified, bounded source-file diagnostic. Do not interpret pooled sample "
            "rates as population-wide recall or market prevalence."
        ),
    }
    if excluded_sample_id is not None:
        manifest["excluded_sample_id"] = excluded_sample_id
    write_json_once(output / "manifest.json", manifest)
    return {"sample_dir": str(output), "sample_id": sample_id,
            "sample_count": len(rows), "source_complete": source_complete,
            "sample_by_stratum": manifest["sample_by_stratum"]}


def evaluate_eligibility_review(sample_dir: Path, review_file: Path) -> dict[str, Any]:
    """Report stratum-specific false positives/misses, never pooled recall."""
    manifest = json.loads((sample_dir / "manifest.json").read_text())
    sample_path = sample_dir / "sample.jsonl"
    if sha256_file(sample_path) != manifest["sample_sha256"]:
        raise ValueError("Eligibility sample checksum mismatch")
    sample = {row["posting_key"]: row for row in (
        json.loads(line) for line in sample_path.read_text().split("\n") if line.strip()
    )}
    reviews = [json.loads(line) for line in review_file.read_text().splitlines() if line.strip()]
    if (
        len(sample) != manifest["sample_count"] or len(reviews) != len(sample)
        or {row.get("posting_key") for row in reviews} != set(sample)
    ):
        raise ValueError("Every held-out eligibility row needs exactly one review")
    counts: dict[str, Counter[str]] = {stratum: Counter() for stratum in STRATA}
    for review in reviews:
        if not isinstance(review.get("technical_role"), bool):
            raise ValueError("Unreviewed eligibility decision")
        row = sample[review["posting_key"]]
        stratum = row["stratum"]
        counts[stratum]["reviewed"] += 1
        counts[stratum]["technical"] += int(review["technical_role"])
    by_stratum = {
        stratum: {
            "reviewed": values["reviewed"],
            "technical": values["technical"],
            "technical_fraction": (
                round(values["technical"] / values["reviewed"], 4)
                if values["reviewed"] else None
            ),
        }
        for stratum, values in counts.items()
    }
    report = {
        "version": ELIGIBILITY_REVIEW_VERSION,
        "sample_id": manifest["sample_id"],
        "source_complete": manifest["source_complete"],
        "sample_count": len(sample),
        "by_stratum": by_stratum,
        "review_sha256": sha256_file(review_file),
        "sample_sha256": manifest["sample_sha256"],
        "interpretation": (
            "Accepted technical fraction estimates precision only within the selected "
            "source files. Technical fractions in rejected strata expose potential misses; "
            "they are not population-wide recall. Partial inventory is pilot only."
            if not manifest["source_complete"] else
            "Stratum-specific title-rule diagnostics on selected source files. "
            "Do not pool stratified fractions into overall recall or market prevalence."
        ),
    }
    write_json_once(sample_dir / f"evaluation-{report['review_sha256'][:12]}.json", report)
    return report
