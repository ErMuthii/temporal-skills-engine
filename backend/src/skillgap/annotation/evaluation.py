"""Measure vacancy-splitting quality against completed human labels."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from skillgap.annotation.io import read_jsonl, write_json
from skillgap.annotation.models import AlertAnnotation, SampleItem
from skillgap.ingestion.manifest import sha256_file, utc_now
from skillgap.preprocessing.models import VacancyCandidate


def _normalise_title(title: str | None) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", title or "")).strip().casefold()


def _boundary_matches(predicted: list[int], gold: list[int], tolerance: int) -> int:
    remaining = gold.copy()
    matched = 0
    for position in predicted:
        options = [value for value in remaining if abs(value - position) <= tolerance]
        if options:
            best = min(options, key=lambda value: abs(value - position))
            remaining.remove(best)
            matched += 1
    return matched


def evaluate_sample(
    sample_path: Path,
    labels_path: Path,
    candidates_path: Path,
    *,
    boundary_tolerance_lines: int = 2,
    output_path: Path | None = None,
) -> dict[str, Any]:
    """Report sample metrics without exposing alert or vacancy text."""

    if boundary_tolerance_lines < 0:
        raise ValueError("boundary tolerance must be non-negative")
    sample = read_jsonl(sample_path, SampleItem)
    labels = read_jsonl(labels_path, AlertAnnotation) if labels_path.exists() else []
    candidates = read_jsonl(candidates_path, VacancyCandidate)
    sample_by_key = {item.message_key: item for item in sample}
    labels_by_key = {label.message_key: label for label in labels}
    if len(sample_by_key) != len(sample) or len(labels_by_key) != len(labels):
        raise ValueError("Sample or labels contain duplicate message keys")
    if set(labels_by_key) - set(sample_by_key):
        raise ValueError("Labels contain a message outside the selected sample")
    for key, existing_label in labels_by_key.items():
        if existing_label.source_content_hash != sample_by_key[key].source_content_hash:
            raise ValueError("A label refers to changed source content")

    predicted_by_key: dict[str, list[VacancyCandidate]] = defaultdict(list)
    for candidate in candidates:
        if candidate.source_message_key in sample_by_key:
            predicted_by_key[candidate.source_message_key].append(candidate)
    for rows in predicted_by_key.values():
        rows.sort(key=lambda item: item.vacancy_ordinal)

    assessed = 0
    exact_count = 0
    absolute_error = 0
    predicted_boundaries = 0
    gold_boundaries = 0
    matched_boundaries = 0
    titles_compared = 0
    titles_exact = 0
    relevance: Counter[str] = Counter()
    market_scope: Counter[str] = Counter()
    market_scope_basis: Counter[str] = Counter()
    explicit_market_scope: Counter[str] = Counter()
    date_basis: Counter[str] = Counter()
    strata: dict[str, Counter[str]] = defaultdict(Counter)
    for item in sample:
        label = labels_by_key.get(item.message_key)
        if label is None or label.decision in {"unclear", "deferred"}:
            continue
        predicted = predicted_by_key.get(item.message_key, [])
        gold_count = len(label.vacancies)
        assessed += 1
        strata[item.stratum]["assessed"] += 1
        if len(predicted) == gold_count:
            exact_count += 1
            strata[item.stratum]["exact_count"] += 1
            for candidate, vacancy in zip(predicted, label.vacancies, strict=True):
                titles_compared += 1
                titles_exact += _normalise_title(candidate.title_candidate) == _normalise_title(
                    vacancy.title
                )
        error = abs(len(predicted) - gold_count)
        absolute_error += error
        strata[item.stratum]["absolute_count_error"] += error

        predicted_starts = [row.source_start_line for row in predicted[1:]]
        gold_starts = [row.start_line for row in label.vacancies[1:]]
        predicted_boundaries += len(predicted_starts)
        gold_boundaries += len(gold_starts)
        matched_boundaries += _boundary_matches(
            predicted_starts, gold_starts, boundary_tolerance_lines
        )
        relevance.update(row.tech_relevance for row in label.vacancies)
        market_scope.update(row.market_scope for row in label.vacancies)
        market_scope_basis.update(row.market_scope_basis for row in label.vacancies)
        explicit_market_scope.update(
            row.market_scope
            for row in label.vacancies
            if row.market_scope_basis in {"explicit_in_role", "explicit_in_alert"}
        )
        date_basis.update(row.posting_date_basis for row in label.vacancies)

    boundary_precision = matched_boundaries / predicted_boundaries if predicted_boundaries else None
    boundary_recall = matched_boundaries / gold_boundaries if gold_boundaries else None
    result: dict[str, Any] = {
        "schema_version": "splitter-evaluation/v1",
        "evaluated_at": utc_now().isoformat(),
        "input_sha256": {
            "sample": sha256_file(sample_path),
            "labels": sha256_file(labels_path) if labels_path.exists() else None,
            "candidates": sha256_file(candidates_path),
        },
        "sample_size": len(sample),
        "labelled": sum(label.decision != "deferred" for label in labels),
        "assessed": assessed,
        "unclear": sum(label.decision == "unclear" for label in labels),
        "deferred": sum(label.decision == "deferred" for label in labels),
        "pending": len(sample) - sum(label.decision != "deferred" for label in labels),
        "exact_count_accuracy": exact_count / assessed if assessed else None,
        "mean_absolute_count_error": absolute_error / assessed if assessed else None,
        "boundary_tolerance_lines": boundary_tolerance_lines,
        "boundary_precision": boundary_precision,
        "boundary_recall": boundary_recall,
        "boundary_support": {
            "predicted": predicted_boundaries,
            "gold": gold_boundaries,
            "matched": matched_boundaries,
        },
        "title_exact_match_rate_on_count_correct_alerts": (
            titles_exact / titles_compared if titles_compared else None
        ),
        "titles_compared": titles_compared,
        "gold_tech_relevance": dict(relevance),
        "gold_market_scope": dict(market_scope),
        "gold_market_scope_basis": dict(market_scope_basis),
        "gold_explicit_market_scope": dict(explicit_market_scope),
        "gold_posting_date_basis": dict(date_basis),
        "by_sample_stratum": {
            name: {
                "assessed": counts["assessed"],
                "exact_count_accuracy": (
                    counts["exact_count"] / counts["assessed"] if counts["assessed"] else None
                ),
                "mean_absolute_count_error": (
                    counts["absolute_count_error"] / counts["assessed"]
                    if counts["assessed"]
                    else None
                ),
            }
            for name, counts in sorted(strata.items())
        },
        "interpretation": (
            "The sample includes explicit-heading alerts and balances fallback alerts by year. "
            "Overall metrics are unweighted and should not be presented as archive-wide estimates. "
            "Undefined rates are null until relevant labels or boundaries exist. "
            "Source-curated Kenya relevance is not explicit vacancy location evidence."
        ),
    }
    if output_path is not None:
        if output_path.resolve() in {
            sample_path.resolve(),
            labels_path.resolve(),
            candidates_path.resolve(),
        }:
            raise ValueError("evaluation output must differ from source files")
        write_json(output_path, result)
    return result
