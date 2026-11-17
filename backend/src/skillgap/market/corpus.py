"""Audit a public CSV and freeze a bounded, reproducible posting cohort."""

import csv
import hashlib
import io
import json
import re
import zipfile
from collections import Counter
from collections.abc import Iterator
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from skillgap.ingestion.manifest import sha256_file

KAGGLE_CSV = "foreign_jobs.release_candidate_v14_enriched.kaggle.csv"
KAGGLE_URL = "https://www.kaggle.com/datasets/q1n9huan/global-job-market-postings-dataset"
OPENJOB_REPO = "scholarweave/Jobs-Dataset-v2"
OPENJOB_REVISION = "c364cb2b42f835da744e5bd4da32a9d66f06d605"
ADAPTER_VERSION = "global-postings-v1"
ROLE_RULES = (
    (
        "cybersecurity",
        r"\b(?:security|cybersecurity|soc|penetration)\b.*\b(?:engineer|analyst|tester|architect)\b",
    ),
    ("quality_assurance", r"\b(?:qa|quality assurance|sdet|test automation|test engineer)\b"),
    (
        "infrastructure",
        r"\b(?:devops|sre|site reliability|platform|cloud|systems|network)\b.*"
        r"\b(?:engineer|developer|architect|administrator)\b",
    ),
    (
        "data_ai",
        r"\b(?:data|machine learning|ml|ai|artificial intelligence|analytics)\b.*"
        r"\b(?:scientist|engineer|analyst|researcher|developer|architect)\b",
    ),
    (
        "mobile_development",
        r"\b(?:mobile|ios|android|flutter|react native)\b.*\b(?:engineer|developer)\b",
    ),
    (
        "software_engineering",
        r"\b(?:software|backend|back.end|frontend|front.end|full.stack|web|python|java|javascript|typescript|rust|golang|c\+\+|ruby|rails|react|application)\b.*\b(?:engineer|developer|architect|programmer)\b|\b(?:engineer|developer)\b.*\b(?:software|backend|frontend|full.stack)\b",
    ),
)
SEEKING = re.compile(
    r"\b(?:seeking|looking for)\s+(?:(?:a|an|my next|new)\s+)?"
    r"(?:job|work|employment|opportunit\w*)\b"
    r"|\b(?:available for hire|willing to relocate|graduate seeking)\b"
    r"|\b(?:resume|résumé|cv)\s*:",
    re.I,
)


def digest_json(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


def parse_timestamp(value: Any) -> datetime | None:
    if value is None or not str(value).strip():
        return None
    raw = str(value).strip()
    try:
        if re.fullmatch(r"\d{10,13}(?:\.\d+)?", raw):
            number = float(raw)
            result = datetime.fromtimestamp(number / 1000 if number > 10**11 else number, UTC)
        else:
            result = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            result = result.replace(tzinfo=UTC) if result.tzinfo is None else result.astimezone(UTC)
        return result if 2000 <= result.year <= 2100 else None
    except (ValueError, OverflowError, OSError):
        return None


def role_family(title: str) -> str | None:
    """Classify explicit titles, never skills in the description or supplier role labels."""
    for family, pattern in ROLE_RULES:
        if re.search(pattern, title, re.I):
            return family
    return None


def normalized_description(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


class PostingRecord(BaseModel):
    posting_key: str = Field(pattern=r"^[a-f0-9]{64}$")
    source: str
    source_job_id: str
    source_url: str
    title: str
    company: str
    description_text: str = Field(min_length=200, max_length=50000)
    text_sha256: str
    row_sha256: str
    posted_at: datetime
    observed_at: datetime | None
    date_basis: str = "source_posted_at"
    country: str | None
    country_basis: str = "supplier_normalization_unverified"
    role_family: str
    role_basis: str = "title_rules_v1"
    source_metadata: dict[str, Any] = Field(default_factory=dict)


def kaggle_rows(archive: Path) -> list[dict[str, str]]:
    with zipfile.ZipFile(archive) as bundle:
        info = bundle.getinfo(KAGGLE_CSV)
        if info.file_size > 250_000_000:
            raise ValueError("CSV exceeds the bounded audit size")
        with bundle.open(info) as handle:
            reader = csv.DictReader(io.TextIOWrapper(handle, encoding="utf-8-sig"))
            required = {"title", "description", "source", "source_job_id", "job_url", "posted_at"}
            if not required.issubset(reader.fieldnames or []):
                raise ValueError("Unexpected Kaggle CSV schema")
            return list(reader)


def audit_kaggle(archive: Path) -> dict[str, Any]:
    rows = kaggle_rows(archive)
    dates = [parse_timestamp(row["posted_at"]) for row in rows]
    hn = [row for row in rows if row["source"] == "hnhiring"]
    return {
        "source": KAGGLE_URL,
        "version": 1,
        "archive_sha256": sha256_file(archive),
        "rows": len(rows),
        "columns": list(rows[0]) if rows else [],
        "valid_dates": sum(value is not None for value in dates),
        "missing_invalid_dates": sum(value is None for value in dates),
        "date_min": min((value.isoformat() for value in dates if value), default=None),
        "date_max": max((value.isoformat() for value in dates if value), default=None),
        "sources": dict(Counter(row["source"].split(":")[0] for row in rows)),
        "descriptions_200_to_50000_chars": sum(
            200 <= len(row["description"].strip()) <= 50000 for row in rows
        ),
        "country_unknown": sum(
            row.get("country_normalized", "Unknown") in {"", "Unknown"} for row in rows
        ),
        "hnhiring_by_month": dict(
            sorted(
                Counter(
                    value.strftime("%Y-%m")
                    for row in hn
                    if (value := parse_timestamp(row["posted_at"]))
                ).items()
            )
        ),
        "hnhiring_jobseeker_cues": sum(
            bool(SEEKING.search(row["description"][:1800])) for row in hn
        ),
        "limitations": [
            "HN entries are hiring posts/comments; a post can advertise several positions.",
            "HN contains jobseeker comments and unreliable supplier-generated titles.",
            "Mixed live ATS snapshots and historical HN posts must not be pooled into a trend.",
            "Supplier skill lists are predictions, not independent gold annotations.",
            "July 2026 is an incomplete collection month; the file is not a current live feed.",
        ],
    }


def audit_openjob(metadata_path: Path, sample_path: Path, full_sample_path: Path) -> dict[str, Any]:
    """Audit both variants of one historical day and the full file inventory."""
    import pyarrow.parquet as pq  # type: ignore[import-untyped]

    metadata = json.loads(metadata_path.read_text())
    paths = [
        entry["rfilename"]
        for entry in metadata["siblings"]
        if entry["rfilename"].startswith("data/changes/minimal/")
    ]
    table = pq.read_table(sample_path)
    records = table.to_pylist()
    full = pq.ParquetFile(full_sample_path)
    full_descriptions = invalid_json = 0
    full_events: Counter[str] = Counter()
    for batch in full.iter_batches(
        batch_size=256, columns=["event_type", "record_quality", "job_model_json"]
    ):
        for row in batch.to_pylist():
            full_events[str(row["event_type"])] += 1
            try:
                payload = json.loads(row["job_model_json"] or "{}")
                text = str(payload.get("description_plain") or "").strip()
                full_descriptions += 200 <= len(text) <= 50000
            except (json.JSONDecodeError, TypeError, AttributeError):
                invalid_json += 1
    return {
        "source": f"https://huggingface.co/datasets/{OPENJOB_REPO}",
        "revision": metadata["sha"],
        "metadata_sha256": sha256_file(metadata_path),
        "inventory_change_files": len(paths),
        "inventory_first_date": min(path.split("date=")[1][:10] for path in paths),
        "inventory_last_date": max(path.split("date=")[1][:10] for path in paths),
        "sample_file": sample_path.name,
        "sample_sha256": sha256_file(sample_path),
        "sample_rows": len(records),
        "sample_columns": table.column_names,
        "sample_event_types": dict(Counter(str(row.get("event_type")) for row in records)),
        "sample_record_quality": dict(Counter(str(row.get("record_quality")) for row in records)),
        "sample_usable_descriptions": sum(
            200 <= len(str(row.get("description_plain") or "").strip()) <= 50000 for row in records
        ),
        "full_sample_sha256": sha256_file(full_sample_path),
        "full_sample_rows": full.metadata.num_rows,
        "full_sample_event_types": dict(full_events),
        "full_sample_usable_descriptions": full_descriptions,
        "full_sample_invalid_json": invalid_json,
        "limitations": [
            "This audit covers the inventory and both variants of one day, not every row.",
            "Legacy status changes cannot safely establish new-versus-updated postings.",
            "Observation time differs from source posting time; initial crawls are not new demand.",
            "Modern events have a short history relative to the historical HN source.",
        ],
    }


def freeze_corpus(
    archive: Path,
    output_root: Path,
    *,
    start: date,
    end: date,
    max_postings: int = 10000,
) -> Path:
    if start >= end or start.day != 1 or end.day != 1 or end > date(2026, 7, 1):
        raise ValueError("Choose full months before July 2026; end is exclusive")
    if max_postings < 1 or max_postings > 20000:
        raise ValueError("max_postings must be 1–20000")
    excluded: Counter[str] = Counter()
    candidates: list[PostingRecord] = []
    for raw in kaggle_rows(archive):
        if raw["source"] != "hnhiring":
            excluded["different_source_family"] += 1
            continue
        posted = parse_timestamp(raw["posted_at"])
        if posted is None or not start <= posted.date() < end:
            excluded["outside_period_or_invalid_date"] += 1
            continue
        text = raw["description"].strip()
        if not 200 <= len(text) <= 50000:
            excluded["missing_short_or_oversize_description"] += 1
            continue
        if SEEKING.search(text[:1800]):
            excluded["jobseeker_cues"] += 1
            continue
        family = role_family(raw["title"])
        if family is None:
            excluded["title_not_explicit_technical_role"] += 1
            continue
        if not raw["source_job_id"].strip() or not raw["job_url"].startswith(
            "https://news.ycombinator.com/item?id="
        ):
            excluded["missing_source_identity"] += 1
            continue
        country = raw.get("country_normalized", "").strip()
        candidates.append(
            PostingRecord(
                posting_key=digest_json([raw["source"], raw["source_job_id"]]),
                source=raw["source"],
                source_job_id=raw["source_job_id"],
                source_url=raw["job_url"],
                title=raw["title"],
                company=raw.get("company", ""),
                description_text=text,
                text_sha256=hashlib.sha256(text.encode()).hexdigest(),
                row_sha256=digest_json(raw),
                posted_at=posted,
                observed_at=parse_timestamp(raw.get("curated_at")),
                country=None if country in {"", "Unknown"} else country,
                role_family=family,
            )
        )
    candidates.sort(key=lambda row: (row.posted_at, row.posting_key))
    records: list[PostingRecord] = []
    seen_ids: set[str] = set()
    seen_text: set[str] = set()
    for row in candidates:
        normalized = hashlib.sha256(
            normalized_description(row.description_text).encode()
        ).hexdigest()
        if row.posting_key in seen_ids or normalized in seen_text:
            excluded["duplicate_id_or_normalized_text"] += 1
            continue
        seen_ids.add(row.posting_key)
        seen_text.add(normalized)
        records.append(row)
    if not records or len(records) > max_postings:
        raise ValueError(
            f"Eligible cohort has {len(records)} postings; "
            "narrow the dates or increase the explicit cap"
        )
    by_month = Counter(row.posted_at.strftime("%Y-%m") for row in records)
    if len(by_month) < 6 or min(by_month.values()) < 30:
        raise ValueError("Cohort lacks six usable months with at least 30 postings each")
    lines = "".join(row.model_dump_json(exclude={"source_metadata"}) + "\n" for row in records)
    corpus_hash = hashlib.sha256(lines.encode()).hexdigest()
    parameters = {
        "start": start.isoformat(),
        "end_exclusive": end.isoformat(),
        "source": "hnhiring",
        "max_postings": max_postings,
        "adapter_version": ADAPTER_VERSION,
    }
    identity = {
        "postings_sha256": corpus_hash,
        "parameters": parameters,
        "archive_sha256": sha256_file(archive),
    }
    corpus_id = digest_json(identity)
    target = output_root / corpus_id
    if target.exists():
        load_corpus(target)
        return target
    target.mkdir(parents=True)
    (target / "postings.jsonl").write_text(lines)
    manifest = {
        **identity,
        "corpus_id": corpus_id,
        "created_at": datetime.now(UTC).isoformat(),
        "source_url": KAGGLE_URL,
        "source_version": "1",
        "license_label": "CC0",
        "posting_count": len(records),
        "by_month": dict(sorted(by_month.items())),
        "by_role": dict(Counter(row.role_family for row in records)),
        "by_country": dict(Counter(row.country or "Unknown" for row in records)),
        "exclusions": dict(excluded),
        "analysis_unit": "unique hiring post, not positions or hires",
        "deduplication": (
            "source ID and whitespace-normalized exact description; keep earliest within cohort"
        ),
        "limitations": [
            "International HN hiring-post sample, "
            "not a representative global labour-market census.",
            "Latest complete period in this frozen source is June 2026, not current live demand.",
            "Title-based role assignment and supplier country normalization are unverified.",
            "Multi-position posts can remain; metrics count unique posts, "
            "never inferred position counts.",
            "Skill mentions are not automatically required skills; "
            "extraction still needs independent evaluation.",
            "Near-duplicate or edited reposts may remain after exact-text deduplication.",
        ],
    }
    (target / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return target


def verified_corpus_manifest(path: Path) -> dict[str, Any]:
    manifest: dict[str, Any] = json.loads((path / "manifest.json").read_text())
    if sha256_file(path / "postings.jsonl") != manifest["postings_sha256"]:
        raise ValueError("Frozen corpus checksum mismatch")
    identity = {key: manifest[key] for key in ("postings_sha256", "parameters", "archive_sha256")}
    if digest_json(identity) != manifest["corpus_id"]:
        raise ValueError("Frozen corpus identity mismatch")
    return manifest


def iter_corpus_records(path: Path, manifest: dict[str, Any]) -> Iterator[PostingRecord]:
    start = date.fromisoformat(manifest["parameters"]["start"])
    end = date.fromisoformat(manifest["parameters"]["end_exclusive"])
    # JSON permits literal Unicode line separators inside strings. str.splitlines()
    # treats these as record boundaries and corrupts otherwise valid JSONL.
    with (path / "postings.jsonl").open(encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            row = PostingRecord.model_validate_json(line)
            if (
                hashlib.sha256(row.description_text.encode()).hexdigest() != row.text_sha256
                or not start <= row.posted_at.date() < end
            ):
                raise ValueError("Frozen posting text or date mismatch")
            yield row


def validate_corpus(path: Path) -> dict[str, Any]:
    """Validate a frozen corpus without retaining all descriptions in memory."""
    manifest = verified_corpus_manifest(path)
    seen: set[str] = set()
    count = 0
    for row in iter_corpus_records(path, manifest):
        if row.posting_key in seen:
            raise ValueError("Frozen corpus count or identity mismatch")
        seen.add(row.posting_key)
        count += 1
    if count != manifest["posting_count"]:
        raise ValueError("Frozen corpus count or identity mismatch")
    return manifest


def load_corpus(path: Path) -> tuple[dict[str, Any], list[PostingRecord]]:
    manifest = validate_corpus(path)
    return manifest, list(iter_corpus_records(path, manifest))
