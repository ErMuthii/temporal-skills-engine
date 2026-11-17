"""Deterministic held-out review samples and human-gold extraction metrics."""

import gzip
import hashlib
import heapq
import json
import math
import random
from collections import Counter, defaultdict
from collections.abc import Iterator
from itertools import zip_longest
from pathlib import Path
from typing import Any

from skillgap.annotation.taxonomy import SKILL_IDS, TAXONOMY_VERSION, TechnologyVocabulary
from skillgap.ingestion.manifest import sha256_file
from skillgap.market.cloud import write_json_once
from skillgap.market.corpus import PostingRecord, digest_json

EVALUATION_VERSION = "openjob-independent-review/v1"


def _priority(seed: str, key: str) -> int:
    return int(hashlib.sha256(f"{seed}:{key}".encode()).hexdigest(), 16)


def _offer(heap: list[tuple[int, str, dict[str, Any]]], row: dict[str, Any],
           seed: str, limit: int) -> None:
    item = (-_priority(seed, row["posting_key"]), row["posting_key"], row)
    if len(heap) < limit:
        heapq.heappush(heap, item)
    elif item > heap[0]:
        heapq.heapreplace(heap, item)


def _best(heap: list[tuple[int, str, dict[str, Any]]]) -> list[dict[str, Any]]:
    return [item[2] for item in sorted(heap, reverse=True)]


def _records(corpus_path: Path) -> Iterator[dict[str, Any]]:
    manifest = json.loads((corpus_path / "manifest.json").read_text())
    if sha256_file(corpus_path / "postings.jsonl") != manifest["postings_sha256"]:
        raise ValueError("Frozen posting corpus checksum mismatch")
    sidecar = corpus_path / "extractions.jsonl.gz"
    if sha256_file(sidecar) != manifest["extractions_sha256"]:
        raise ValueError("Frozen extraction sidecar checksum mismatch")
    with (
        (corpus_path / "postings.jsonl").open(encoding="utf-8") as postings,
        gzip.open(sidecar, "rt", encoding="utf-8") as extractions,
    ):
        for posting_line, extraction_line in zip_longest(postings, extractions):
            if posting_line is None or extraction_line is None:
                raise ValueError("Corpus postings and extraction sidecar have different lengths")
            posting = PostingRecord.model_validate_json(posting_line)
            sidecar_row = json.loads(extraction_line)
            if sidecar_row["posting_key"] != posting.posting_key:
                raise ValueError("Posting and extraction sidecar order mismatch")
            yield {
                "posting_key": posting.posting_key,
                "title": posting.title,
                "role_family": posting.role_family,
                "posted_at": posting.posted_at.isoformat(),
                "country": posting.country,
                "description_text": posting.description_text,
                "predictions": sidecar_row["extraction"]["mentions"],
            }


def create_review_sample(
    corpus_path: Path, output_root: Path, *, count: int = 48,
    seed: str = "independent-review-v1",
    exclude_sample_dir: Path | None = None,
) -> dict[str, Any]:
    """Reserve records across role/month strata, including zero-mention examples."""
    if not 12 <= count <= 300 or not seed.strip():
        raise ValueError("Choose 12–300 review examples and a non-empty seed")
    corpus_manifest = json.loads((corpus_path / "manifest.json").read_text())
    if corpus_manifest.get("source") != "openjobdata" and (
        corpus_manifest.get("parameters", {}).get("source") != "openjobdata"
    ):
        raise ValueError("This review sampler expects a consolidated OpenJobData corpus")
    excluded_keys: set[str] = set()
    excluded_sample_id: str | None = None
    if exclude_sample_dir is not None:
        excluded_manifest = json.loads((exclude_sample_dir / "manifest.json").read_text())
        excluded_path = exclude_sample_dir / "sample.jsonl"
        if (
            excluded_manifest.get("corpus_id") != corpus_manifest.get("corpus_id")
            or sha256_file(excluded_path) != excluded_manifest.get("sample_sha256")
        ):
            raise ValueError("Excluded sample is not from this verified corpus")
        excluded_keys = set(excluded_manifest["heldout_posting_keys"])
        with excluded_path.open(encoding="utf-8") as handle:
            sample_keys = [json.loads(line)["posting_key"] for line in handle if line.strip()]
        if (
            len(excluded_keys) != excluded_manifest.get("sample_count")
            or len(sample_keys) != len(excluded_keys)
            or set(sample_keys) != excluded_keys
        ):
            raise ValueError("Excluded sample has duplicate or mismatched posting keys")
        excluded_sample_id = excluded_manifest["sample_id"]
    by_stratum: dict[tuple[str, str], list[tuple[int, str, dict[str, Any]]]] = defaultdict(list)
    zero: list[tuple[int, str, dict[str, Any]]] = []
    global_best: list[tuple[int, str, dict[str, Any]]] = []
    zero_target = (
        min(8, count // 4) if exclude_sample_dir is None else min(30, count // 5)
    )
    seen = 0
    for row in _records(corpus_path):
        seen += 1
        if row["posting_key"] in excluded_keys:
            continue
        _offer(by_stratum[(row["role_family"], row["posted_at"][:7])], row, seed, 1)
        _offer(global_best, row, seed, count * 5)
        if not row["predictions"]:
            _offer(zero, row, seed, zero_target)
    if seen != corpus_manifest["posting_count"] or seen < count:
        raise ValueError("Corpus count mismatch or too few postings for the review sample")
    selected: dict[str, dict[str, Any]] = {}
    for key in sorted(by_stratum):
        for row in _best(by_stratum[key]):
            selected.setdefault(row["posting_key"], row)
    if len(selected) > count:
        selected = dict(sorted(selected.items(),
                               key=lambda item: _priority(seed, item[0]))[:count])
    minimum_zero = min(zero_target, len(zero))
    zero_count = sum(not row["predictions"] for row in selected.values())
    for row in _best(zero):
        if zero_count >= minimum_zero or len(selected) >= count:
            break
        if row["posting_key"] not in selected:
            selected[row["posting_key"]] = row
            zero_count += 1
    for row in _best(global_best):
        if len(selected) >= count:
            break
        selected.setdefault(row["posting_key"], row)
    if len(selected) != count:
        raise ValueError("Could not fill the independent review sample")
    rows = [selected[key] for key in sorted(selected)]
    sample_text = "".join(json.dumps(row, sort_keys=True, ensure_ascii=False) + "\n"
                          for row in rows)
    identity = [EVALUATION_VERSION, corpus_manifest["corpus_id"], seed]
    if excluded_sample_id is not None:
        identity.append(excluded_sample_id)
    identity.append([row["posting_key"] for row in rows])
    sample_id = digest_json(identity)
    output = output_root / sample_id
    output.mkdir(parents=True, exist_ok=True)
    sample_path = output / "sample.jsonl"
    if sample_path.exists() and sample_path.read_text() != sample_text:
        raise ValueError("Existing independent sample differs")
    if not sample_path.exists():
        sample_path.write_text(sample_text)
    template = "".join(
        json.dumps({"posting_key": row["posting_key"], "technical_role": None,
                    "gold_mentions": None}, sort_keys=True) + "\n"
        for row in rows
    )
    template_path = output / "review-template.jsonl"
    if template_path.exists() and template_path.read_text() != template:
        raise ValueError("Existing review template differs")
    if not template_path.exists():
        template_path.write_text(template)
    manifest = {
        "version": EVALUATION_VERSION,
        "sample_id": sample_id,
        "corpus_id": corpus_manifest["corpus_id"],
        "source_complete": corpus_manifest.get("source_complete") is True,
        "sample_count": count,
        "seed": seed,
        "excluded_sample_id": excluded_sample_id,
        "excluded_posting_count": len(excluded_keys),
        "sample_sha256": sha256_file(sample_path),
        "review_template_sha256": sha256_file(template_path),
        "heldout_posting_keys": [row["posting_key"] for row in rows],
        "strata": dict(sorted(Counter(
            f"{row['role_family']}:{row['posted_at'][:7]}" for row in rows
        ).items())),
        "zero_prediction_examples": sum(not row["predictions"] for row in rows),
        "status": "awaiting_independent_human_review",
        "instruction": (
            "For each sample description, mark technical_role true/false and every explicitly "
            "mentioned technology/tool/methodology span with start_char, end_char, and skill_id "
            "(null if outside the current taxonomy). Leave no record unreviewed. "
            "Do not use these held-out records for model tuning."
        ),
    }
    write_json_once(output / "manifest.json", manifest)
    return {"sample_path": str(sample_path), "review_template": str(template_path),
            "sample_id": sample_id, "sample_count": count,
            "source_complete": manifest["source_complete"],
            "zero_prediction_examples": manifest["zero_prediction_examples"]}


def _ratio(numerator: int, denominator: int) -> float | None:
    return round(numerator / denominator, 4) if denominator else None


def _wilson(successes: int, total: int) -> list[float] | None:
    """Descriptive 95% Wilson interval; mention independence is not assumed for inference."""
    if total == 0:
        return None
    z = 1.96
    p = successes / total
    divisor = 1 + z * z / total
    midpoint = (p + z * z / (2 * total)) / divisor
    radius = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / divisor
    return [round(max(0.0, midpoint - radius), 4), round(min(1.0, midpoint + radius), 4)]


def _clustered_interval(
    posting_counts: list[Counter[str]], prefix: str, denominator_parts: tuple[str, str]
) -> list[float] | None:
    """Bootstrap whole postings so correlated mentions are resampled together."""
    if len(posting_counts) < 2:
        return None
    values: list[float] = []
    rng = random.Random(20261018)
    for _ in range(1000):
        pooled: Counter[str] = Counter()
        for _ in range(len(posting_counts)):
            pooled.update(posting_counts[rng.randrange(len(posting_counts))])
        numerator = pooled[f"{prefix}_tp"]
        denominator = numerator + pooled[f"{prefix}_{denominator_parts[1]}"]
        if denominator:
            values.append(numerator / denominator)
    if not values:
        return None
    values.sort()
    return [round(values[int(0.025 * (len(values) - 1))], 4),
            round(values[int(0.975 * (len(values) - 1))], 4)]


def _metrics(totals: Counter[str], postings: list[Counter[str]], prefix: str) -> dict[str, Any]:
    tp, fp, fn = (totals[f"{prefix}_{part}"] for part in ("tp", "fp", "fn"))
    return {
        "tp": tp, "fp": fp, "fn": fn,
        "precision": _ratio(tp, tp + fp),
        "recall": _ratio(tp, tp + fn),
        "f1": _ratio(2 * tp, 2 * tp + fp + fn),
        "precision_wilson_95": _wilson(tp, tp + fp),
        "recall_wilson_95": _wilson(tp, tp + fn),
        "precision_clustered_bootstrap_95": _clustered_interval(postings, prefix, ("tp", "fp")),
        "recall_clustered_bootstrap_95": _clustered_interval(postings, prefix, ("tp", "fn")),
    }


def evaluate_review(
    sample_dir: Path,
    review_file: Path,
    predictions_file: Path | None = None,
    taxonomy_file: Path | None = None,
) -> dict[str, Any]:
    """Score independent human labels; missing/incomplete reviews fail closed."""
    taxonomy_version = TAXONOMY_VERSION
    taxonomy_ids = SKILL_IDS
    if taxonomy_file is not None:
        taxonomy = TechnologyVocabulary.model_validate_json(
            taxonomy_file.read_text(encoding="utf-8")
        )
        taxonomy_version = taxonomy.version
        taxonomy_ids = frozenset(term.id for term in taxonomy.terms)
        if len(taxonomy_ids) != len(taxonomy.terms):
            raise ValueError("Evaluation taxonomy contains duplicate skill IDs")
    manifest = json.loads((sample_dir / "manifest.json").read_text())
    sample_path = sample_dir / "sample.jsonl"
    if sha256_file(sample_path) != manifest["sample_sha256"]:
        raise ValueError("Independent sample checksum mismatch")
    # Literal U+2028/U+2029 can occur inside valid JSON strings. splitlines()
    # treats those characters as row boundaries, whereas JSONL uses only LF.
    with sample_path.open(encoding="utf-8") as handle:
        sample = {row["posting_key"]: row for row in (
            json.loads(line) for line in handle if line.strip()
        )}
    prediction_sha256 = manifest["sample_sha256"]
    prediction_source = "frozen_v3_sidecar"
    prediction_batch_id: str | None = None
    if predictions_file is not None:
        prediction_sha256 = sha256_file(predictions_file)
        prediction_source = "versioned_batch_export"
        with predictions_file.open(encoding="utf-8") as handle:
            prediction_rows = [json.loads(line) for line in handle if line.strip()]
        if (
            len(prediction_rows) != len(sample)
            or {row.get("posting_key") for row in prediction_rows} != set(sample)
        ):
            raise ValueError("Prediction export must cover the exact held-out sample")
        versions = {row.get("taxonomy_version") for row in prediction_rows}
        batches = {row.get("batch_id") for row in prediction_rows}
        if len(versions) != 1 or None in versions or len(batches) != 1 or None in batches:
            raise ValueError("Prediction export must use one versioned batch and taxonomy")
        if versions != {taxonomy_version}:
            raise ValueError("Prediction taxonomy differs from the evaluation taxonomy")
        prediction_batch_id = next(iter(batches))
        for exported in prediction_rows:
            posting = sample[exported["posting_key"]]
            text = posting["description_text"]
            if exported.get("source_text_hash") != hashlib.sha256(text.encode()).hexdigest():
                raise ValueError("Prediction export source text hash differs from held-out sample")
            mentions = exported.get("mentions")
            if not isinstance(mentions, list):
                raise ValueError("Prediction export has no mention list")
            for mention in mentions:
                if not isinstance(mention, dict):
                    raise ValueError("Prediction export has an invalid mention")
                start, end = mention.get("start_char"), mention.get("end_char")
                if (
                    type(start) is not int or type(end) is not int
                    or not 0 <= start < end <= len(text)
                    or text[start:end] != mention.get("surface")
                    or (mention.get("skill_id") is not None
                        and mention.get("skill_id") not in taxonomy_ids)
                ):
                    raise ValueError("Prediction export has an invalid source span")
            posting["predictions"] = mentions
    with review_file.open(encoding="utf-8") as handle:
        reviews = [json.loads(line) for line in handle if line.strip()]
    if (
        len(sample) != manifest["sample_count"]
        or len(reviews) != len(sample)
        or {row.get("posting_key") for row in reviews} != set(sample)
    ):
        raise ValueError("Every held-out posting must have exactly one review")
    totals: Counter[str] = Counter()
    posting_counts: list[Counter[str]] = []
    pathway_counts: dict[str, list[Counter[str]]] = defaultdict(list)
    for review in reviews:
        row = sample[review["posting_key"]]
        if not isinstance(review.get("technical_role"), bool) or not isinstance(
            review.get("gold_mentions"), list
        ):
            raise ValueError("Unreviewed posting or missing exhaustive gold mentions")
        one: Counter[str] = Counter()
        one["postings"] = 1
        one["zero_prediction_postings"] = not row["predictions"]
        if not review["technical_role"]:
            if review["gold_mentions"]:
                raise ValueError("Nontechnical posting cannot have technical gold spans")
            one["false_eligible_postings"] = 1
            totals.update(one)
            posting_counts.append(one)
            pathway_counts[row["role_family"]].append(one)
            continue
        one["technical_postings"] = 1
        one["zero_prediction_technical_postings"] = not row["predictions"]
        predicted_spans = {(item["start_char"], item["end_char"])
                           for item in row["predictions"]}
        predicted_normalized = {
            (item["start_char"], item["end_char"], item.get("skill_id"))
            for item in row["predictions"]
        }
        predicted_ids = {item["skill_id"] for item in row["predictions"]
                         if item.get("skill_id")}
        gold_spans: set[tuple[int, int]] = set()
        gold_normalized: set[tuple[int, int, str | None]] = set()
        gold_ids: set[str] = set()
        for mention in review["gold_mentions"]:
            start, end, skill_id = (
                mention.get("start_char"), mention.get("end_char"), mention.get("skill_id")
            )
            if (
                type(start) is not int or type(end) is not int
                or not 0 <= start < end <= len(row["description_text"])
                or (skill_id is not None and skill_id not in taxonomy_ids)
                or (start, end) in gold_spans
            ):
                raise ValueError("Invalid or duplicate human gold span or taxonomy ID")
            gold_spans.add((start, end))
            gold_normalized.add((start, end, skill_id))
            if skill_id is None:
                one["gold_mentions_outside_taxonomy"] += 1
            else:
                gold_ids.add(skill_id)
        one["span_tp"] = len(predicted_spans & gold_spans)
        one["span_fp"] = len(predicted_spans - gold_spans)
        one["span_fn"] = len(gold_spans - predicted_spans)
        one["normalized_span_tp"] = len(predicted_normalized & gold_normalized)
        one["normalized_span_fp"] = len(predicted_normalized - gold_normalized)
        one["normalized_span_fn"] = len(gold_normalized - predicted_normalized)
        one["id_tp"] = len(predicted_ids & gold_ids)
        one["id_fp"] = len(predicted_ids - gold_ids)
        one["id_fn"] = len(gold_ids - predicted_ids)
        one["zero_prediction_with_gold"] = not row["predictions"] and bool(gold_spans)
        totals.update(one)
        posting_counts.append(one)
        pathway_counts[row["role_family"]].append(one)
    report = {
        "version": EVALUATION_VERSION,
        "metrics_version": "v2-versioned-predictions",
        "sample_id": manifest["sample_id"],
        "corpus_id": manifest["corpus_id"],
        "source_complete": manifest["source_complete"],
        "sample_count": len(sample),
        "technical_postings": totals["technical_postings"],
        "false_eligible_postings": totals["false_eligible_postings"],
        "gold_mentions_outside_taxonomy": totals["gold_mentions_outside_taxonomy"],
        "zero_prediction_postings": totals["zero_prediction_postings"],
        "zero_prediction_technical_postings": totals["zero_prediction_technical_postings"],
        "zero_prediction_with_gold": totals["zero_prediction_with_gold"],
        "exact_span_metrics": _metrics(totals, posting_counts, "span"),
        "normalized_span_metrics": _metrics(totals, posting_counts, "normalized_span"),
        "canonical_id_per_posting_metrics": _metrics(totals, posting_counts, "id"),
        "by_pathway": {
            role: {
                "sample_count": len(rows),
                "technical_postings": sum(row["technical_postings"] for row in rows),
                "zero_prediction_postings": sum(row["zero_prediction_postings"] for row in rows),
                "exact_span_metrics": _metrics(sum(rows, Counter()), rows, "span"),
                "canonical_id_per_posting_metrics": _metrics(sum(rows, Counter()), rows, "id"),
            }
            for role, rows in sorted(pathway_counts.items())
        },
        "review_sha256": sha256_file(review_file),
        "sample_sha256": manifest["sample_sha256"],
        "prediction_sha256": prediction_sha256,
        "prediction_source": prediction_source,
        "prediction_batch_id": prediction_batch_id,
        "taxonomy_version": taxonomy_version,
        "taxonomy_sha256": sha256_file(taxonomy_file) if taxonomy_file else None,
        "uncertainty_note": (
            "Wilson intervals are descriptive mention-level bounds; clustered bootstrap "
            "resamples postings to account for within-posting dependence. "
            "Small pathway groups remain unstable."
        ),
        "interpretation": (
            "Pilot-only extraction diagnostics; incomplete source inventory cannot support "
            "market percentages." if not manifest["source_complete"] else
            "Human-reviewed extraction diagnostics; assess source coverage and uncertainty "
            "before publishing skill percentages."
        ),
    }
    write_json_once(
        sample_dir / f"evaluation-v2-{report['review_sha256'][:12]}-{prediction_sha256[:12]}.json",
        report,
    )
    return report
