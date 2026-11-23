"""Publish a versioned union of a dictionary cohort and accepted LLM extractions."""

import argparse
import csv
import gzip
import hashlib
import json
import re
from collections import Counter
from collections.abc import Iterable, Iterator, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from skillgap.annotation.taxonomy import TechnologyVocabulary
from skillgap.core.config import settings
from skillgap.market.corpus import digest_json
from skillgap.market.learning_activities import CYBERSECURITY_NAMES, normalized_name

FIELDS = {
    "languages": "language",
    "tools": "tool",
    "skills": "skill",
    "libraries_frameworks": "framework",
    "certifications": "certification",
}
PATHWAYS = {
    "software_web": "software_engineering",
    "data_ai_bi": "data_ai",
    "cloud_platform": "infrastructure",
    "devops_sre": "infrastructure",
    "cybersecurity": "cybersecurity",
    "software_qa": "quality_assurance",
    "mobile": "mobile_development",
    "mobile_development": "mobile_development",
    "networks_it_support": "infrastructure",
}
BASELINE = "e246c310eb0b45948bb37599d9e8ca3956f6c1251869d065c3c66d57d5765ed3"


def identity(source: dict[str, Any]) -> str:
    key = source.get("lifecycle_id") or source.get("posting_key")
    if not isinstance(key, str) or not key:
        raise ValueError("Source record has no valid posting identity")
    return key


def rank(record: dict[str, Any]) -> tuple[int, str, str]:
    provider = record.get("provider", "")
    return (
        2 if provider in ("chatgpt", "groq") else 1,
        record.get("completed_at") or "",
        record.get("_file", ""),
    )


def candidates(root: Path) -> Iterator[dict[str, Any]]:
    for path in sorted((root / "sources").rglob("*.jsonl.gz")):
        if path.parent.name != "parts" or "high075-buckets-01-47" in str(path):
            continue
        with gzip.open(path, "rt") as stream:
            for line in stream:
                row = json.loads(line)
                row["_file"] = str(path)
                yield row
    for path in sorted((root.parent / "extraction_planning/a40-chat-source/parts").glob("*.gz")):
        with gzip.open(path, "rt") as stream:
            for line in stream:
                row = json.loads(line)
                row["_file"] = str(path)
                yield row
    recovery = root.parent / "extraction_planning/chat-extraction-recovery"
    for provider in ("groq", "chatgpt"):
        path = recovery / provider / "accepted.jsonl"
        with path.open() as stream:
            for line in stream:
                row = json.loads(line)
                row["provider"] = provider
                row["_file"] = str(path)
                yield row
    path = root.parent / "extraction_planning/colab_t4_v4_listings_1051.csv"
    with path.open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            if row["status"] != "ok":
                continue
            yield {
                "status": "ok",
                "source": row,
                "extraction": json.loads(row["extraction_json"]),
                "provider": "colab-v4",
                "_file": str(path),
            }


def choose(
    records: Iterable[dict[str, Any]], *, exclude_empty_chat: bool = False
) -> tuple[dict[str, dict[str, Any]], Counter[str]]:
    selected: dict[str, dict[str, Any]] = {}
    counts: Counter[str] = Counter()
    for row in records:
        counts["records_read"] += 1
        if row.get("status") != "ok" or not isinstance(row.get("extraction"), dict):
            counts["failed_or_incomplete_skipped"] += 1
            continue
        source = row.get("source", {})
        key = source.get("posting_key") or row.get("posting_key")
        if not key or type(row["extraction"].get("is_tech")) is not bool:
            counts["malformed_skipped"] += 1
            continue
        day = (source.get("posted_at") or "")[:10]
        if not "2025-01-01" <= day < "2026-11-01":
            counts["outside_window_skipped"] += 1
            continue
        if (
            exclude_empty_chat
            and row.get("provider") in ("chatgpt", "groq")
            and row["extraction"]["is_tech"]
            and not any(row["extraction"].get(field) for field in FIELDS)
        ):
            counts["empty_chat_extractions_deferred"] += 1
            continue
        counts["ok_records"] += 1
        row["posting_key"] = key
        if key not in selected or rank(row) > rank(selected[key]):
            selected[key] = row
    counts["distinct_llm_postings"] = len(selected)
    return selected, counts


def surface_spans(
    text: str, surface: str, folded: str | None = None
) -> list[tuple[int, int]]:
    folded = text.casefold() if folded is None else folded
    needle = surface.casefold()
    if len(folded) != len(text) or len(needle) != len(surface) or "ı" in text:
        pattern = r"(?<!\w)" + re.escape(surface) + r"(?!\w)"
        return [(m.start(), m.end()) for m in re.finditer(pattern, text, re.I)]
    spans = []
    offset = 0
    while needle:
        start = folded.find(needle, offset)
        if start < 0:
            break
        end = start + len(needle)
        left = start == 0 or not (text[start - 1].isalnum() or text[start - 1] == "_")
        right = end == len(text) or not (text[end].isalnum() or text[end] == "_")
        if left and right:
            spans.append((start, end))
        offset = start + 1
    return spans


def country_value(value: str | None) -> str | None:
    return value if value and len(value) <= 100 else None


def build_evidence(
    text: str, extraction: dict[str, Any], terms: dict[str, dict[str, Any]],
    aliases: dict[str, str], counts: Counter[str],
) -> list[tuple[int, int, str]]:
    matches: list[tuple[int, int, str]] = []
    folded = text.casefold()
    for field, kind in FIELDS.items():
        for item in extraction.get(field, []):
            surface = item["text"].strip()
            if len(surface) > 200:
                counts["oversize_item_names_unmapped"] += 1
                continue
            if not surface:
                continue
            spans = surface_spans(text, surface, folded)
            if not spans:
                counts["items_without_description_span"] += 1
                continue
            skill_id = aliases.get(surface.casefold())
            if skill_id is None:
                skill_id = "llm-" + hashlib.sha256(surface.casefold().encode()).hexdigest()[:20]
                aliases[surface.casefold()] = skill_id
                terms[skill_id] = {
                    "id": skill_id,
                    "name": surface,
                    "category": "LLM observed",
                    "kind": kind,
                    "aliases": [],
                    "match_case": len(surface) <= 2,
                }
            matches.extend((a, b, skill_id) for a, b in spans)
    chosen: list[tuple[int, int, str]] = []
    for start, end, skill_id in sorted(set(matches), key=lambda v: (v[0], -(v[1] - v[0]))):
        if chosen and start < chosen[-1][1]:
            continue
        chosen.append((start, end, skill_id))
    return chosen


def copy_rows(
    cur: psycopg.Cursor[dict[str, Any]], table: str, columns: Sequence[str],
    rows: Iterable[Sequence[Any]],
) -> None:
    with cur.copy(f"COPY {table} ({','.join(columns)}) FROM STDIN") as copy:
        for row in rows:
            copy.write_row(row)


def merge(args: argparse.Namespace) -> None:
    root = args.root
    root.mkdir(parents=True, exist_ok=True)
    selected, counts = choose(candidates(root), exclude_empty_chat=args.exclude_empty_chat)
    if not args.exclude_empty_chat and any(
        r.get("provider") in ("chatgpt", "groq")
        and r["extraction"]["is_tech"]
        and not any(r["extraction"].get(field) for field in FIELDS)
        for r in selected.values()
    ):
        raise ValueError(
            "Empty chat extractions require an explicit disposition before publication"
        )
    print(dict(counts), flush=True)
    # Preserve the precise accepted snapshot independently of later worker writes.
    snapshot = root / "accepted-snapshot.jsonl"
    with snapshot.open("w") as stream:
        for key in sorted(selected):
            stream.write(json.dumps(selected[key], ensure_ascii=False) + "\n")
    snapshot_hash = hashlib.sha256(snapshot.read_bytes()).hexdigest()
    sources = {}
    wanted = set(selected)
    cache = root / "source-cache.jsonl.gz"
    if cache.exists():
        with gzip.open(cache, "rt") as stream:
            for line in stream:
                row = json.loads(line)
                if row["posting_key"] in wanted:
                    sources[row["posting_key"]] = row
    for archive in args.archives:
        if wanted <= sources.keys():
            break
        with gzip.open(archive, "rt") as stream:
            for line in stream:
                match = re.search(r'"posting_key"\s*:\s*"([a-f0-9]{64})"', line[:300])
                if match and match[1] in wanted:
                    row = json.loads(line)
                    sources[row["posting_key"]] = row
        print("Source descriptions found:", len(sources), flush=True)
    missing = wanted - sources.keys()
    if missing:
        raise ValueError(f"{len(missing)} accepted posting descriptions are absent")
    with gzip.open(cache.with_suffix(".tmp"), "wt") as stream:
        for row in sources.values():
            stream.write(json.dumps(row, ensure_ascii=False) + "\n")
    cache.with_suffix(".tmp").replace(cache)
    url = settings.database_url.replace("postgresql+psycopg://", "postgresql://")
    with psycopg.connect(url, row_factory=dict_row) as conn:
        cur = conn.cursor()
        baseline = cur.execute(
            "SELECT * FROM market_corpora WHERE corpus_id=%s", (BASELINE,)
        ).fetchone()
        batch = cur.execute(
            "SELECT * FROM market_extraction_batches WHERE corpus_id=%s "
            "AND status='completed' ORDER BY created_at DESC LIMIT 1",
            (BASELINE,),
        ).fetchone()
        if baseline is None or batch is None:
            raise ValueError("The baseline corpus and completed batch must be imported first")
        old = cur.execute(
            "SELECT posting_key,source_job_id FROM market_postings WHERE corpus_id=%s", (BASELINE,)
        ).fetchall()
        by_lifecycle = {r["source_job_id"]: r["posting_key"] for r in old}
        oldkeys = {r["posting_key"] for r in old}
        vocabulary_row = cur.execute(
            "SELECT document FROM skill_vocabularies WHERE taxonomy_version=%s",
            (batch["config"]["taxonomy_version"],),
        ).fetchone()
        if vocabulary_row is None:
            raise ValueError("Baseline vocabulary is missing")
        vocab = vocabulary_row["document"]
        terms = {t["id"]: t for t in vocab["terms"]}
        aliases = {
            s.casefold(): t["id"] for t in vocab["terms"] for s in [t["name"], *t["aliases"]]
        }
        overlays: dict[str, dict[str, Any]] = {}
        canonical_lifecycles = dict(by_lifecycle)
        for key, result in selected.items():
            source = sources[key]
            target = canonical_lifecycles.setdefault(identity(source), key)
            result["_canonical_key"] = target
            if target not in overlays or rank(result) > rank(overlays[target]):
                overlays[target] = result
        data = []
        for index, result in enumerate(overlays.values(), 1):
            if index % 10000 == 0:
                print("Mapped LLM evidence:", index, flush=True)
            key = result["posting_key"]
            source = sources[key]
            e = result["extraction"]
            if source.get("country") and country_value(source["country"]) is None:
                counts["invalid_country_values_unknown"] += 1
            if e["is_tech"]:
                spans = build_evidence(source["description_text"], e, terms, aliases, counts)
            else:
                spans = []
            data.append((result, source, spans))
        config = {
            "method": "dictionary_llm_merge",
            "baseline_batch_id": batch["batch_id"],
            "accepted_snapshot_sha256": snapshot_hash,
            "window": ["2025-01-01", "2026-11-01"],
            "conflict_policy": "chat over GPU, then latest successful response",
            "source_complete": True,
        }
        corpus_id = digest_json(
            {"baseline": BASELINE, "snapshot": snapshot_hash, "merge_version": 1}
        )
        version = "llm-merged/v1-" + corpus_id[:12]
        vocab = TechnologyVocabulary.model_validate(
            {"version": version, "terms": sorted(terms.values(), key=lambda t: t["id"])}
        ).model_dump(mode="json")
        config.update(taxonomy_version=version, taxonomy_sha256=digest_json(vocab))
        batch_id = digest_json({"corpus_id": corpus_id, "config": config})
        now = datetime.now(UTC)
        excluded = sum(
            not r["extraction"]["is_tech"] and r["_canonical_key"] in oldkeys
            for r in overlays.values()
        )
        added = sum(
            r["extraction"]["is_tech"] and r["_canonical_key"] not in oldkeys
            for r in overlays.values()
        )
        updated = sum(
            r["extraction"]["is_tech"] and r["_canonical_key"] in oldkeys for r in overlays.values()
        )
        manifest = {
            **{
                k: baseline["manifest"][k]
                for k in (
                    "source_url",
                    "source_version",
                    "license_label",
                    "analysis_unit",
                    "limitations",
                )
                if k in baseline["manifest"]
            },
            "corpus_id": corpus_id,
            "created_at": now.isoformat(),
            "posting_count": baseline["posting_count"] - excluded + added,
            "parameters": {"start": "2025-01-01", "end_exclusive": "2026-11-01"},
            "source_complete": True,
            "baseline_corpus_id": BASELINE,
            "llm_coverage_partial": True,
            "merge_config": config,
            "baseline_postings": baseline["posting_count"],
            "llm_added": added,
            "llm_updated": updated,
            "llm_nontech_removed_from_baseline": excluded,
            "llm_records_by_provider": dict(
                Counter(r.get("provider") or "cloud-gpu" for r in overlays.values())
            ),
            "audit_counts": dict(counts),
        }
        (root / "merge-plan.json").write_text(json.dumps(manifest, indent=2) + "\n")
        print(json.dumps(manifest, indent=2), flush=True)
        if not args.publish:
            return
        if cur.execute(
            "SELECT 1 FROM market_extraction_batches WHERE batch_id=%s", (batch_id,)
        ).fetchone():
            raise ValueError("This exact snapshot is already published")
        cur.execute(
            "INSERT INTO market_corpora VALUES (%s,%s,%s,%s)",
            (corpus_id, now, manifest["posting_count"], Jsonb(manifest)),
        )
        cur.execute(
            "INSERT INTO skill_vocabularies VALUES (%s,%s,%s,%s)",
            (version, config["taxonomy_sha256"], Jsonb(vocab), now),
        )
        copy_rows(
            cur,
            "skills",
            ["taxonomy_version", "skill_id", "name", "category", "kind", "aliases"],
            (
                (version, t["id"], t["name"], t["category"], t.get("kind"), Jsonb(t["aliases"]))
                for t in vocab["terms"]
            ),
        )
        cur.execute(
            "INSERT INTO market_extraction_batches VALUES (%s,%s,%s,%s,%s,%s)",
            (batch_id, corpus_id, now, None, "partial", Jsonb(config)),
        )
        cur.execute(
            "CREATE TEMP TABLE overlay_keys (posting_key varchar(64) PRIMARY KEY) ON COMMIT DROP"
        )
        copy_rows(
            cur,
            "overlay_keys",
            ["posting_key"],
            ((r["_canonical_key"],) for r in overlays.values()),
        )
        cur.execute(
            """
            INSERT INTO market_postings
            (corpus_id,posting_key,source,source_job_id,source_url,title,company,
             description_text,text_sha256,posted_at,period,observed_at,country,
             role_family,provenance)
            SELECT %s,p.posting_key,p.source,p.source_job_id
            ,p.source_url,p.title,p.company,p.description_text,p.text_sha256,p.posted_at
            ,p.period,p.observed_at,p.country,p.role_family,p.provenance FROM
            market_postings p WHERE p.corpus_id=%s AND NOT EXISTS (SELECT 1 FROM
            overlay_keys o WHERE o.posting_key=p.posting_key)
            """,
            (corpus_id, BASELINE),
        )
        cur.execute(
            """
            INSERT INTO market_posting_extractions
            (batch_id,posting_key,corpus_id,mention_count,result) SELECT
            %s,e.posting_key,%s,e.mention_count,e.result FROM market_posting_extractions
            e WHERE e.batch_id=%s AND NOT EXISTS (SELECT 1 FROM overlay_keys o WHERE
            o.posting_key=e.posting_key)
            """,
            (batch_id, corpus_id, batch["batch_id"]),
        )
        cur.execute(
            """
            INSERT INTO market_skill_evidence (batch_id,posting_key,start_char,end_char,
            surface,taxonomy_version,skill_id,model_score)
            SELECT %s,e.posting_key,e.start_char,e.end_char,e.surface,%s,e.skill_id,
            e.model_score FROM
            market_skill_evidence e WHERE e.batch_id=%s AND NOT EXISTS (SELECT 1 FROM
            overlay_keys o WHERE o.posting_key=e.posting_key)
            """,
            (batch_id, version, batch["batch_id"]),
        )
        postings: list[tuple[Any, ...]] = []
        extractions: list[tuple[Any, ...]] = []
        evidence: list[tuple[Any, ...]] = []
        exclusions = []
        for result, source, spans in data:
            key = result["_canonical_key"]
            e = result["extraction"]
            if not e["is_tech"]:
                exclusions.append(result)
                continue
            date = datetime.fromisoformat(source["posted_at"].replace("Z", "+00:00"))
            observed = source.get("observed_at")
            family = next(
                (PATHWAYS[p] for p in e["pathways"] if p in PATHWAYS),
                e["pathways"][0] if e["pathways"] else "other_digital",
            )
            provenance = {k: v for k, v in source.items() if k != "description_text"}
            provenance.update(
                original_llm_posting_key=source["posting_key"], merge_source=result["_file"]
            )
            postings.append(
                (
                    corpus_id,
                    key,
                    "openjobdata",
                    source.get("lifecycle_id") or source["posting_key"],
                    source.get("source_url") or "",
                    source["title"],
                    "",
                    source["description_text"],
                    source["text_sha256"],
                    date,
                    date.date().replace(day=1),
                    datetime.fromisoformat(observed.replace("Z", "+00:00")) if observed else None,
                    country_value(source.get("country")),
                    family,
                    Jsonb(provenance),
                )
            )
            extractions.append(
                (
                    batch_id,
                    key,
                    corpus_id,
                    len(spans),
                    Jsonb(
                        {
                            "method": "llm",
                            "structured_extraction": e,
                            "provider": result.get("provider") or "cloud-gpu",
                            "source_text_hash": source["text_sha256"],
                            "taxonomy_version": version,
                            "raw_response_provenance": {
                                k: v for k, v in result.items() if k not in ("source", "extraction")
                            },
                        }
                    ),
                )
            )
            evidence.extend(
                (batch_id, key, a, b, source["description_text"][a:b], version, sid, None)
                for a, b, sid in spans
            )
        copy_rows(
            cur,
            "market_postings",
            [
                "corpus_id",
                "posting_key",
                "source",
                "source_job_id",
                "source_url",
                "title",
                "company",
                "description_text",
                "text_sha256",
                "posted_at",
                "period",
                "observed_at",
                "country",
                "role_family",
                "provenance",
            ],
            postings,
        )
        copy_rows(
            cur,
            "market_posting_extractions",
            ["batch_id", "posting_key", "corpus_id", "mention_count", "result"],
            extractions,
        )
        copy_rows(
            cur,
            "market_skill_evidence",
            [
                "batch_id",
                "posting_key",
                "start_char",
                "end_char",
                "surface",
                "taxonomy_version",
                "skill_id",
                "model_score",
            ],
            evidence,
        )
        actual = cur.execute(
            "SELECT count(*) AS n FROM market_postings WHERE corpus_id=%s", (corpus_id,)
        ).fetchone()
        assert actual is not None
        actual_count = actual["n"]
        complete = cur.execute(
            "SELECT count(*) AS n FROM market_posting_extractions WHERE batch_id=%s", (batch_id,)
        ).fetchone()
        assert complete is not None
        complete_count = complete["n"]
        if actual_count != manifest["posting_count"] or complete_count != actual_count:
            raise ValueError(f"Merged counts differ: {actual}, {complete}")
        cur.execute(
            "UPDATE market_extraction_batches SET status='completed',completed_at=%s "
            "WHERE batch_id=%s",
            (datetime.now(UTC), batch_id),
        )
        manifest["by_month"] = {
            str(r["period"])[:7]: r["n"]
            for r in cur.execute(
                "SELECT period,count(*) n FROM market_postings WHERE corpus_id=%s "
                "GROUP BY period ORDER BY period",
                (corpus_id,),
            ).fetchall()
        }
        manifest["limitations"] = [
            *baseline["manifest"].get("limitations", []),
            "This cohort combines baseline dictionary extractions with accepted LLM outputs.",
            "LLM coverage is partial and reflects which worker shards completed.",
            "LLM skill names are observed phrases, not independently adjudicated labels.",
        ]
        for column, name in (("role_family", "by_role"), ("country", "by_country")):
            manifest[name] = {
                str(r["value"] or "Unknown"): r["n"]
                for r in cur.execute(
                    f"SELECT {column} value,count(*) n FROM market_postings "
                    f"WHERE corpus_id=%s GROUP BY {column}",
                    (corpus_id,),
                ).fetchall()
            }
        manifest["scope"] = "Baseline cohort enriched by accepted LLM tech decisions"
        cur.execute(
            "UPDATE market_corpora SET manifest=%s WHERE corpus_id=%s", (Jsonb(manifest), corpus_id)
        )
        conn.commit()
        with (root / "nontech-exclusions.jsonl").open("w") as stream:
            for r in exclusions:
                stream.write(json.dumps(r) + "\n")
        manifest["batch_id"] = batch_id
        (root / "published.json").write_text(json.dumps(manifest, indent=2) + "\n")
        print("PUBLISHED", batch_id, actual_count, flush=True)


def reporting_terms(
    terms: list[dict[str, Any]], support: dict[str, int], minimum: int = 3
) -> list[dict[str, Any]]:
    return [
        t for t in terms if not t["id"].startswith("llm-") or support.get(t["id"], 0) >= minimum
    ]


def cybersecurity_domain_term(term: dict[str, Any]) -> bool:
    return term["id"] == "skill:cybersecurity" or (
        normalized_name(term["name"]) in CYBERSECURITY_NAMES
    )


def curate_reports(
    root: Path, parent_id: str, *, retire_cybersecurity: bool = False, publish: bool = True,
    expected_batch_id: str | None = None,
) -> str:
    url = settings.database_url.replace("postgresql+psycopg://", "postgresql://")
    with psycopg.connect(url, row_factory=dict_row) as conn:
        cur = conn.cursor()
        parent = cur.execute(
            "SELECT * FROM market_extraction_batches WHERE batch_id=%s", (parent_id,)
        ).fetchone()
        if parent is None or parent["status"] != "completed":
            raise ValueError("Choose a completed parent extraction batch")
        vocabulary_row = cur.execute(
            "SELECT document FROM skill_vocabularies WHERE taxonomy_version=%s",
            (parent["config"]["taxonomy_version"],),
        ).fetchone()
        if vocabulary_row is None:
            raise ValueError("Parent vocabulary is missing")
        document = vocabulary_row["document"]
        support = {
            r["skill_id"]: r["n"]
            for r in cur.execute(
                "SELECT skill_id,count(DISTINCT posting_key) n FROM market_skill_evidence "
                "WHERE batch_id=%s AND skill_id LIKE 'llm-%%' GROUP BY skill_id",
                (parent_id,),
            )
        }
        terms = document["terms"] if retire_cybersecurity else reporting_terms(
            document["terms"], support,
        )
        retired = sorted(
            t["id"] for t in terms if retire_cybersecurity and cybersecurity_domain_term(t)
        )
        terms = [t for t in terms if t["id"] not in retired]
        print("Reporting vocabulary:", len(terms), "of", len(document["terms"]), flush=True)
        version = "llm-report/v1-" + digest_json([parent_id, 3])[:12]
        if retire_cybersecurity:
            version = "llm-report/v2-" + digest_json([parent_id, 3, retired])[:12]
            impacted = cur.execute(
                "SELECT count(DISTINCT posting_key) AS postings, count(*) AS mentions "
                "FROM market_skill_evidence WHERE batch_id=%s AND skill_id=ANY(%s)",
                (parent_id, retired),
            ).fetchone()
            print("Retired domain terms:", retired, "impact:", impacted, flush=True)
        vocabulary = TechnologyVocabulary.model_validate({"version": version, "terms": terms})
        doc = vocabulary.model_dump(mode="json")
        config = {
            **parent["config"],
            "raw_parent_batch_id": parent_id,
            "reporting_minimum_new_skill_postings": 3,
            "taxonomy_version": version,
            "taxonomy_sha256": digest_json(doc),
        }
        if retire_cybersecurity:
            config["reporting_retired_domain_ids"] = retired
        bid = digest_json({"corpus_id": parent["corpus_id"], "config": config})
        if expected_batch_id is not None and bid != expected_batch_id:
            raise ValueError("The curated reporting batch does not match the release pin")
        if not publish:
            print("Preview only. Candidate batch:", bid, "vocabulary:", version, flush=True)
            return bid
        if expected_batch_id is not None:
            existing = cur.execute(
                "SELECT status,corpus_id,config FROM market_extraction_batches WHERE batch_id=%s",
                (bid,),
            ).fetchone()
            if existing is not None:
                if (existing["status"], existing["corpus_id"], existing["config"]) != (
                    "completed", parent["corpus_id"], config,
                ):
                    raise ValueError("The existing reporting batch does not match the release")
                return bid
        now = datetime.now(UTC)
        manifest_path = root / "published.json"
        manifest = json.loads(manifest_path.read_text())
        if manifest["batch_id"] != parent_id and retire_cybersecurity:
            raise ValueError("The local publishing manifest must point to the completed parent")
        cur.execute(
            "INSERT INTO skill_vocabularies VALUES (%s,%s,%s,%s)",
            (version, config["taxonomy_sha256"], Jsonb(doc), now),
        )
        copy_rows(
            cur,
            "skills",
            ["taxonomy_version", "skill_id", "name", "category", "kind", "aliases"],
            (
                (version, t["id"], t["name"], t["category"], t.get("kind"), Jsonb(t["aliases"]))
                for t in terms
            ),
        )
        cur.execute(
            "INSERT INTO market_extraction_batches VALUES (%s,%s,%s,%s,%s,%s)",
            (bid, parent["corpus_id"], now, None, "partial", Jsonb(config)),
        )
        cur.execute(
            "INSERT INTO market_posting_extractions "
            "(batch_id,posting_key,corpus_id,mention_count,result) "
            "SELECT %s,posting_key,corpus_id,0,result FROM market_posting_extractions "
            "WHERE batch_id=%s",
            (bid, parent_id),
        )
        cur.execute(
            "INSERT INTO market_skill_evidence "
            "(batch_id,posting_key,start_char,end_char,surface,taxonomy_version,"
            "skill_id,model_score) SELECT %s,e.posting_key,e.start_char,e.end_char,"
            "e.surface,%s,e.skill_id,e.model_score FROM market_skill_evidence e "
            "WHERE e.batch_id=%s AND (e.skill_id IS NULL OR EXISTS "
            "(SELECT 1 FROM skills s WHERE s.taxonomy_version=%s "
            "AND s.skill_id=e.skill_id))",
            (bid, version, parent_id, version),
        )
        # New batch IDs have no planner statistics yet; avoid re-running the aggregate per row.
        cur.execute("SET LOCAL enable_nestloop=off")
        cur.execute(
            "UPDATE market_posting_extractions e SET mention_count=c.n "
            "FROM (SELECT posting_key,count(*) n FROM market_skill_evidence "
            "WHERE batch_id=%s GROUP BY posting_key) c "
            "WHERE e.batch_id=%s AND e.posting_key=c.posting_key",
            (bid, bid),
        )
        cur.execute(
            "UPDATE market_extraction_batches SET status='completed',completed_at=%s "
            "WHERE batch_id=%s",
            (datetime.now(UTC), bid),
        )
        conn.commit()
        if not retire_cybersecurity:
            (root / "published-raw.json").write_text(json.dumps(manifest, indent=2) + "\n")
        else:
            manifest["reporting_retired_domain_ids"] = retired
        manifest.update(
            batch_id=bid,
            raw_parent_batch_id=parent_id,
            reporting_vocabulary_terms=len(terms),
            reporting_minimum_new_skill_postings=3,
        )
        manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
        print("REPORTING BATCH", bid, flush=True)
        return bid


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--archives", type=Path, nargs="+", default=[])
    parser.add_argument("--curate-batch")
    parser.add_argument("--publish", action="store_true")
    parser.add_argument(
        "--retire-cybersecurity", action="store_true",
        help="Preview a new reporting vocabulary without the Cybersecurity domain label; "
        "use with --curate-batch and --publish to create the version",
    )
    parser.add_argument(
        "--exclude-empty-chat",
        action="store_true",
        help="Defer incomplete tech chat extractions; preserve baseline records",
    )
    args = parser.parse_args()
    if args.curate_batch:
        curate_reports(
            args.root, args.curate_batch, retire_cybersecurity=args.retire_cybersecurity,
            publish=args.publish or not args.retire_cybersecurity,
        )
    else:
        if args.retire_cybersecurity:
            parser.error("--retire-cybersecurity requires --curate-batch")
        if not args.archives:
            parser.error("--archives is required for a merge")
        merge(args)


if __name__ == "__main__":
    main()
