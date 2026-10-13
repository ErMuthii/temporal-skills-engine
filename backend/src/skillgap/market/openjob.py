"""Schema-aware OpenJobData normalization, coverage audit and immutable pilot export."""

import hashlib
import json
import re
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from html import unescape
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from skillgap.ingestion.manifest import sha256_file
from skillgap.market.corpus import (
    OPENJOB_REPO,
    PostingRecord,
    digest_json,
    load_corpus,
    normalized_description,
    parse_timestamp,
    role_family,
)
from skillgap.market.openjob_sources import file_path, load_plan

ADAPTER_VERSION = "openjob-schema-v1"
TEXT_MIN = 200
TEXT_MAX = 50000


class PlainHTML(HTMLParser):
    """Keep readable source text, excluding markup, script and style content."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.hidden = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"script", "style"}:
            self.hidden += 1
        if tag in {"p", "div", "br", "li", "h1", "h2", "h3", "tr"}:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in {"script", "style"}:
            self.hidden = max(0, self.hidden - 1)
        if tag in {"p", "div", "li", "tr"}:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self.hidden:
            self.parts.append(data)


def html_text(value: str) -> str:
    parser = PlainHTML()
    # Some ATS APIs return escaped HTML. Decode before parsing, not afterwards.
    parser.feed(unescape(value))
    return re.sub(r"[ \t]+", " ", re.sub(r"\n\s*\n+", "\n", "".join(parser.parts))).strip()


def scalar(value: Any) -> str:
    return (
        str(value).strip() if isinstance(value, (str, int)) and not isinstance(value, bool) else ""
    )


def json_object(value: Any) -> tuple[dict[str, Any], bool]:
    # Some migrated/current JSON columns contain a JSON-encoded JSON string.
    # Decode bounded layers strictly; never repair arbitrary syntax or fabricate fields.
    for _ in range(4):
        if value is None or value == "":
            return {}, False
        if isinstance(value, dict):
            return value, False
        if not isinstance(value, str) or len(value) > 2_000_000:
            return {}, True
        try:
            value = json.loads(value)
        except (ValueError, TypeError):
            return {}, True
    return (value, False) if isinstance(value, dict) else ({}, True)


def schema_family(columns: set[str], versions: set[str]) -> str:
    if "record_quality" in columns and "id" in columns:
        family = "legacy"
    elif "posting_id" in columns and "event_type" in columns:
        family = "dated_events"
    elif {"id", "entire_json", "job_model_json", "lifecycle_id"} <= columns:
        family = "active_full_v2"
    elif {"posting_id", "lifecycle_id", "first_seen_at"} <= columns:
        family = "active_minimal_v2"
    else:
        raise ValueError("Unknown OpenJobData schema; refusing to guess identity/date semantics")
    # The pinned repository uses 1.0.0 for dated events and 2.0.0 for current shards.
    accepted = {"1", "2"} if family == "dated_events" else {"2"}
    if any(version.split(".")[0] not in accepted for version in versions):
        raise ValueError(f"Unsupported OpenJobData schema version: {sorted(versions)}")
    return family


def description_candidates(
    row: dict[str, Any], payload: dict[str, Any], raw: dict[str, Any]
) -> Iterator[tuple[str, str]]:
    for label, source in (
        ("column", row),
        ("normalized_payload", payload),
        ("source_payload", raw),
    ):
        for key in (
            "description_plain",
            "descriptionText",
            "descriptionPlain",
            "description_html",
            "description",
            "content",
            "jobDescription",
            "descriptionHtml",
            "Description",
            "JobDescription",
        ):
            value = source.get(key)
            if isinstance(value, str) and value.strip():
                text = html_text(value) if "html" in key.lower() or "<" in value else value.strip()
                yield f"{label}.{key}", text
    # Known ATS wrappers, not an arbitrary walk through skills/requirements/predictions.
    for wrapper in ("job", "data", "job_details", "jobPostingInfo"):
        nested = raw.get(wrapper)
        if isinstance(nested, dict):
            for key in (
                "description",
                "descriptionHtml",
                "content",
                "description_plain",
                "Description",
                "jobDescription",
            ):
                value = nested.get(key)
                if isinstance(value, str) and value.strip():
                    yield f"source_payload.{wrapper}.{key}", html_text(value)


@dataclass
class OpenJobRow:
    posting_id: str
    lifecycle_id: str
    lifecycle_quality: str
    title: str
    description: str
    description_field: str | None
    posted_at: datetime | None
    observed_at: datetime | None
    event_time: datetime | None
    closed_at: datetime | None
    event_type: str
    record_quality: str
    provider: str
    country: str | None
    source_url: str
    company_id: str
    family: str | None
    issues: list[str]
    raw_sha256: str
    schema_version: str
    source_dates: dict[str, str | None]

    @property
    def usable_text(self) -> bool:
        return TEXT_MIN <= len(self.description) <= TEXT_MAX

    def rejection(self) -> str | None:
        if not self.family:
            return "title_not_explicit_technical_role"
        if not self.posting_id:
            return "missing_source_identity"
        if "lifecycle_mismatch" in self.issues:
            return "lifecycle_mismatch"
        if "unknown_event_type" in self.issues:
            return "unknown_event_type"
        if not self.usable_text:
            return "missing_short_or_oversize_description"
        if self.posted_at is None:
            return "missing_invalid_or_future_posted_at"
        if not valid_url(self.source_url):
            return "missing_invalid_source_url"
        return None


def valid_url(value: str) -> bool:
    try:
        parsed = urlsplit(value)
        return parsed.scheme in {"https", "http"} and bool(parsed.hostname)
    except ValueError:
        return False


def adapt_row(raw: dict[str, Any], entry: dict[str, Any], plan: dict[str, Any]) -> OpenJobRow:
    issues: list[str] = []
    payload_key = "normalized_payload" if "normalized_payload" in raw else "job_model_json"
    source_key = "source_payload" if "source_payload" in raw else "entire_json"
    payload, bad_normalized = json_object(raw.get(payload_key))
    source, bad_source = json_object(raw.get(source_key))
    if bad_normalized:
        issues.append("invalid_normalized_json")
    if bad_source:
        issues.append("invalid_source_json")
    posting_id = scalar(raw.get("posting_id")) or scalar(raw.get("id"))
    lifecycle_id = scalar(raw.get("lifecycle_id"))
    quality = "explicit" if lifecycle_id else "legacy_unresolved"
    sequence = raw.get("lifecycle_sequence")
    if lifecycle_id and sequence is not None and lifecycle_id != f"{posting_id}:{sequence}":
        issues.append("lifecycle_mismatch")
    # Do not invent reopen sequences for legacy rows. Keep their ambiguity in provenance.
    lifecycle_id = lifecycle_id or posting_id
    title = scalar(raw.get("title")) or scalar(payload.get("title"))
    selected: tuple[str | None, str] = (None, "")
    for choice in description_candidates(raw, payload, source):
        if selected[0] is None:
            selected = choice
        if TEXT_MIN <= len(choice[1]) <= TEXT_MAX:
            selected = choice
            break
    posted_value = raw.get("posted_at") or payload.get("posted_at")
    posted = parse_timestamp(posted_value)
    if posted is None:
        issues.append("missing_posted_at" if not posted_value else "invalid_posted_at")
    event = parse_timestamp(raw.get("event_time"))
    observed = parse_timestamp(raw.get("first_seen_at")) or parse_timestamp(raw.get("fetched_time"))
    observed = observed or event
    partition = entry.get("partition_date")
    upper = (
        datetime.combine(
            date.fromisoformat(partition) + timedelta(days=1), datetime.min.time(), UTC
        )
        if partition
        else parse_timestamp(plan.get("active_as_of"))
    )
    if upper is None:
        raise ValueError("Acquisition plan lacks a valid as-of time")
    if posted and (posted >= upper if partition else posted > upper):
        issues.append("future_posted_at")
        posted = None
    country = scalar(raw.get("country"))
    if country.lower() in {"", "unknown", "remote", "worldwide", "global", "n/a", "tbc"}:
        country = ""
    event_type = scalar(raw.get("event_type")) or "active_snapshot"
    if event_type not in {
        "active_snapshot",
        "active_insert",
        "active_update",
        "close",
        "legacy_status_change",
        "legacy_proven_close",
    }:
        issues.append("unknown_event_type")
    return OpenJobRow(
        posting_id=posting_id,
        lifecycle_id=lifecycle_id,
        lifecycle_quality=quality,
        title=title,
        description=selected[1],
        description_field=selected[0],
        posted_at=posted,
        observed_at=observed,
        event_time=event,
        closed_at=parse_timestamp(raw.get("closed_at")) or parse_timestamp(raw.get("close_time")),
        event_type=event_type,
        record_quality=scalar(raw.get("record_quality")),
        provider=posting_id.split(":", 1)[0] if ":" in posting_id else "Unknown",
        country=country or None,
        source_url=scalar(raw.get("apply_url")) or scalar(payload.get("apply_url")),
        company_id=scalar(raw.get("company_id")),
        family=role_family(title),
        issues=issues,
        raw_sha256=digest_json(json.loads(json.dumps(raw, default=str))),
        schema_version=scalar(raw.get("schema_version")) or "legacy_unspecified",
        source_dates={
            key: str(raw[key]) if raw.get(key) is not None else None
            for key in (
                "posted_at",
                "first_seen_at",
                "last_seen_at",
                "fetched_time",
                "event_time",
                "closed_at",
                "close_time",
            )
        },
    )


def verified_file(root: Path, plan: dict[str, Any], entry: dict[str, Any]) -> Path:
    path = file_path(root, plan, entry)
    if path.stat().st_size != entry["bytes"] or sha256_file(path) != entry["sha256"]:
        raise ValueError(f"Pinned file checksum/size mismatch: {entry['path']}")
    return path


def iter_file(root: Path, plan: dict[str, Any], entry: dict[str, Any]) -> Iterator[OpenJobRow]:
    import pyarrow.parquet as pq  # type: ignore[import-untyped]

    path = verified_file(root, plan, entry)
    parquet = pq.ParquetFile(path)
    columns = set(parquet.schema_arrow.names)
    schema_family(columns, set())
    for batch in parquet.iter_batches(batch_size=128):
        rows = batch.to_pylist()
        versions = {str(row["schema_version"]) for row in rows if row.get("schema_version")}
        schema_family(columns, versions)
        for raw in rows:
            yield adapt_row(raw, entry, plan)


def audit_coverage(root: Path, plan_path: Path) -> Path:
    import pyarrow.parquet as pq

    plan = load_plan(plan_path)
    summaries: list[dict[str, Any]] = []
    paired: dict[str, dict[str, set[str]]] = {}
    for index, entry in enumerate(plan["files"], 1):
        print(f"Auditing OpenJobData file {index}/{len(plan['files'])}", flush=True)
        counters: Counter[str] = Counter()
        events: Counter[str] = Counter()
        qualities: Counter[str] = Counter()
        issues: Counter[str] = Counter()
        fields: Counter[str] = Counter()
        providers: Counter[str] = Counter()
        countries: Counter[str] = Counter()
        months: Counter[str] = Counter()
        eligible_months: Counter[str] = Counter()
        rejections: Counter[str] = Counter()
        schema_versions: Counter[str] = Counter()
        identities: set[str] = set()
        technical_ids: set[str] = set()
        usable_ids: set[str] = set()
        parquet = pq.ParquetFile(verified_file(root, plan, entry))
        for row in iter_file(root, plan, entry):
            counters["rows"] += 1
            counters["descriptions_present"] += bool(row.description)
            counters["usable_descriptions"] += row.usable_text
            counters["valid_source_dates"] += row.posted_at is not None
            counters["technical_title_rows"] += row.family is not None
            counters["technical_usable_descriptions"] += bool(row.family and row.usable_text)
            counters["technical_valid_source_dates"] += bool(row.family and row.posted_at)
            counters["technical_unknown_country"] += bool(row.family and not row.country)
            counters["explicit_lifecycle_rows"] += row.lifecycle_quality == "explicit"
            events[row.event_type] += 1
            schema_versions[row.schema_version] += 1
            qualities[row.record_quality or "Unspecified"] += 1
            issues.update(row.issues)
            identities.add(row.lifecycle_id)
            fields[row.description_field or "Missing"] += 1
            if row.posted_at:
                months[row.posted_at.strftime("%Y-%m")] += 1
            if row.family:
                technical_ids.add(row.lifecycle_id)
                providers[row.provider] += 1
                countries[row.country or "Unknown"] += 1
                if row.usable_text:
                    usable_ids.add(row.lifecycle_id)
            rejection = row.rejection()
            if rejection:
                rejections[rejection] += 1
            else:
                counters["eligible_rows"] += 1
                assert row.posted_at is not None
                eligible_months[row.posted_at.strftime("%Y-%m")] += 1
        pair_key = entry["path"].replace("/full/", "/VARIANT/").replace("/minimal/", "/VARIANT/")
        paired.setdefault(pair_key, {})[entry["variant"]] = usable_ids
        denomin = counters["technical_title_rows"]
        summaries.append(
            {
                **entry,
                "columns": parquet.schema_arrow.names,
                "schema": schema_family(set(parquet.schema_arrow.names), set()),
                **dict(counters),
                "unique_lifecycle_ids": len(identities),
                "unique_technical_lifecycle_ids": len(technical_ids),
                "duplicate_lifecycle_rows": counters["rows"] - len(identities),
                "technical_description_coverage_pct": (
                    100 * counters["technical_usable_descriptions"] / denomin if denomin else None
                ),
                "events": dict(events),
                "schema_versions": dict(schema_versions),
                "record_quality": dict(qualities),
                "issues": dict(issues),
                "description_fields": dict(fields),
                "technical_providers": dict(providers),
                "technical_countries": dict(countries),
                "posted_months": dict(sorted(months.items())),
                "eligible_posted_months": dict(sorted(eligible_months.items())),
                "row_rejections": dict(rejections),
            }
        )
    report = {
        "adapter_version": ADAPTER_VERSION,
        "adapter_sha256": sha256_file(Path(__file__)),
        "plan_id": plan["plan_id"],
        "revision": plan["revision"],
        "created_at": datetime.now(UTC).isoformat(),
        "scope": plan["scope"],
        "dates": plan["dates"],
        "files": summaries,
        "paired_description_recovery": [
            {
                "pair": key,
                "full_usable_technical_ids": len(pair.get("full", set())),
                "minimal_usable_technical_ids": len(pair.get("minimal", set())),
                "full_only_usable_technical_ids": len(
                    pair.get("full", set()) - pair.get("minimal", set())
                ),
                "minimal_only_usable_technical_ids": len(
                    pair.get("minimal", set()) - pair.get("full", set())
                ),
            }
            for key, pair in paired.items()
        ],
        "limitations": [
            "Selected dates and parts; counts are not population estimates "
            "or a complete time series.",
            "Paired variants describe the same records and must never be added together.",
            "Event rows are not new jobs; legacy rows cannot resolve "
            "insert/update or reopen cycles.",
            "Source posted_at is distinct from observation/closure detection; "
            "no silent date imputation.",
            "Description coverage and technical-title screening "
            "are not extraction accuracy measures.",
        ],
    }
    output = root / "processed/openjob_audit" / f"coverage-{plan['plan_id']}.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2) + "\n")
    return output


def freeze_openjob(
    root: Path,
    plan_path: Path,
    *,
    start: date,
    end: date,
    max_postings: int = 10000,
    allow_sampled: bool = False,
    include_active: bool = False,
) -> Path:
    plan = load_plan(plan_path)
    if not allow_sampled:
        raise ValueError(
            "This acquisition is sampled; --allow-sampled is required for a pilot corpus"
        )
    if start >= end or start.day != 1 or end.day != 1 or not 1 <= max_postings <= 20000:
        raise ValueError("Choose month boundaries (end exclusive) and a 1–20000 posting cap")
    if end > date.fromisoformat(plan["active_as_of"][:10]).replace(day=1):
        raise ValueError("Exclude the incomplete active-as-of month from historical comparisons")
    selected_files = [
        entry
        for entry in plan["files"]
        if entry["variant"] == "full" and (include_active or entry["kind"] != "active")
    ]
    excluded: Counter[str] = Counter()
    chosen: dict[str, tuple[OpenJobRow, dict[str, Any]]] = {}
    versions: Counter[str] = Counter()
    all_dates: dict[str, set[datetime]] = {}
    for entry in selected_files:
        for row in iter_file(root, plan, entry):
            rejection = row.rejection()
            if rejection:
                excluded[rejection] += 1
                continue
            assert row.posted_at is not None
            key = row.lifecycle_id
            all_dates.setdefault(key, set()).add(row.posted_at)
            if not start <= row.posted_at.date() < end:
                excluded["outside_posting_period"] += 1
                continue
            versions[key] += 1
            current = chosen.get(key)
            # Earliest observed usable version; deterministic tie-breaking. Not original-ad text.
            rank = (row.event_time or row.observed_at or row.posted_at, row.raw_sha256)
            if current is None:
                chosen[key] = row, entry
            else:
                old = current[0]
                old_rank = (old.event_time or old.observed_at or old.posted_at, old.raw_sha256)
                if rank < old_rank:
                    chosen[key] = row, entry
                excluded["duplicate_lifecycle_or_event_version"] += 1
    records: list[PostingRecord] = []
    seen_text: dict[str, str] = {}
    explicit_ids = {
        row.posting_id for row, _ in chosen.values() if row.lifecycle_quality == "explicit"
    }
    for key, (row, entry) in sorted(
        chosen.items(), key=lambda item: (item[1][0].posted_at, item[0])
    ):
        if row.lifecycle_quality != "explicit" and row.posting_id in explicit_ids:
            excluded["legacy_row_shadowed_by_explicit_lifecycle"] += 1
            continue
        if len(all_dates[key]) > 1:
            excluded["conflicting_posted_dates_within_lifecycle"] += 1
            continue
        text_hash = hashlib.sha256(normalized_description(row.description).encode()).hexdigest()
        # Within employer only: identical templates at unrelated employers are not duplicate jobs.
        duplicate_key = digest_json([row.company_id or row.posting_id, text_hash])
        if duplicate_key in seen_text and seen_text[duplicate_key] != row.posting_id:
            excluded["same_company_exact_text_duplicate"] += 1
            continue
        seen_text[duplicate_key] = row.posting_id
        assert row.posted_at is not None and row.family is not None
        records.append(
            PostingRecord(
                posting_key=digest_json([OPENJOB_REPO, key]),
                source="openjobdata",
                source_job_id=key,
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
                    "file_path": entry["path"],
                    "file_sha256": entry["sha256"],
                    "partition_date": entry["partition_date"],
                    "company_id": row.company_id,
                    "posting_id": row.posting_id,
                    "lifecycle_id": row.lifecycle_id,
                    "lifecycle_quality": row.lifecycle_quality,
                    "event_type": row.event_type,
                    "record_quality": row.record_quality,
                    "event_time": row.event_time,
                    "closed_at": row.closed_at,
                    "description_field": row.description_field,
                    "provider": row.provider,
                    "schema_version": row.schema_version,
                    "source_dates": row.source_dates,
                    "source_issues": row.issues,
                    "sampled_acquisition": True,
                    "observed_versions": versions[key],
                },
            )
        )
    if not records or len(records) > max_postings:
        raise ValueError(
            f"Pilot has {len(records)} postings; choose different dates or an explicit cap"
        )
    lines = "".join(row.model_dump_json() + "\n" for row in records)
    identity = {
        "postings_sha256": hashlib.sha256(lines.encode()).hexdigest(),
        "archive_sha256": digest_json({entry["path"]: entry["sha256"] for entry in selected_files}),
        "parameters": {
            "start": start.isoformat(),
            "end_exclusive": end.isoformat(),
            "source": "openjobdata",
            "revision": plan["revision"],
            "plan_id": plan["plan_id"],
            "adapter_version": ADAPTER_VERSION,
            "adapter_sha256": sha256_file(Path(__file__)),
            "max_postings": max_postings,
            "allow_sampled": allow_sampled,
            "include_active": include_active,
        },
    }
    corpus_id = digest_json(identity)
    output = root / "processed/global_corpora" / corpus_id
    if output.exists():
        load_corpus(output)
        return output
    manifest = {
        **identity,
        "corpus_id": corpus_id,
        "created_at": datetime.now(UTC).isoformat(),
        "source_url": f"https://huggingface.co/datasets/{OPENJOB_REPO}",
        "source_version": plan["revision"],
        "license_label": "Apache-2.0; source terms also apply",
        "posting_count": len(records),
        "input_files": selected_files,
        "by_month": dict(
            sorted(Counter(row.posted_at.strftime("%Y-%m") for row in records).items())
        ),
        "by_role": dict(Counter(row.role_family for row in records)),
        "by_country": dict(Counter(row.country or "Unknown" for row in records)),
        "exclusions": dict(excluded),
        "analysis_unit": "unique observed posting lifecycle",
        "scope": plan["scope"],
        "limitations": [
            "Sampled acquisition is a pipeline pilot, not representative global demand.",
            "Selected event dates/parts cannot establish a complete historical denominator.",
            "Legacy reopen lifecycles are unresolved; legacy source IDs are counted once.",
            "Where legacy IDs overlap explicit lifecycles, only explicit records are retained; "
            "unresolved historical reopen cycles may be lost.",
            "Earliest available usable text is not necessarily "
            "the text on the original posting date.",
            "Invalid/missing/future source dates excluded; observation dates never substituted.",
            "Exact-text deduplication within company can merge separate identical vacancies.",
            "Title-screened role eligibility and supplier geography need independent evaluation.",
        ],
    }
    output.mkdir(parents=True)
    (output / "postings.jsonl").write_text(lines)
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2, default=str) + "\n")
    load_corpus(output)
    return output
