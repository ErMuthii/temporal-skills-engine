"""Batch local GLiNER proposals; human labels are never written here."""

from __future__ import annotations

import hashlib
import importlib
import importlib.metadata
import re
import sys
from collections import Counter
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

from skillgap.annotation.dataset import CanonicalVacancy
from skillgap.annotation.io import read_jsonl, write_json, write_jsonl
from skillgap.annotation.skills import SkillSuggestionSet, SuggestedSkill
from skillgap.annotation.taxonomy import TAXONOMY_VERSION, TECHNOLOGY_TERMS, TechnologyTerm
from skillgap.ingestion.manifest import sha256_file, utc_now

DEFAULT_MODEL = "urchade/gliner_small-v2.1"
ENTITY_LABELS = [
    "technical skill",
    "software tool",
    "programming language",
    "database",
    "cloud platform",
]
Predictor = Callable[[str], list[dict[str, Any]]]


def _normalise(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip()).casefold()


ALIASES: dict[str, str] = {}
for term in TECHNOLOGY_TERMS:
    for alias in [term.name, *term.aliases]:
        normalized = _normalise(alias)
        if normalized in ALIASES and ALIASES[normalized] != term.id:
            raise ValueError(f"Conflicting technology alias: {alias}")
        ALIASES[normalized] = term.id


def alias_matches(
    text: str, terms: Iterable[TechnologyTerm] | None = None
) -> Iterator[tuple[TechnologyTerm, re.Match[str]]]:
    """Explicit alias matches for any vocabulary; no taxonomy validation, never inference.

    `terms` defaults to the configured vocabulary. Pass another to match a specific taxonomy
    version, for example the one a market report was extracted with.
    """
    # Most vocabulary labels are absent from any one posting. A cheap substring
    # gate avoids hundreds of regex scans while retaining the original regex for
    # exact boundaries and offsets. Fold whitespace because the regex accepts
    # runs of spaces/newlines between words. Python's IGNORECASE also matches
    # ASCII i against dotless ı, which casefold does not, so bypass that gate.
    folded_text = " ".join(text.casefold().split())
    safe_prefilter = "\u0131" not in text
    for term in terms if terms is not None else TECHNOLOGY_TERMS:
        for alias in [term.name, *term.aliases]:
            if (
                safe_prefilter
                and alias.isascii()
                and " ".join(alias.casefold().split()) not in folded_text
            ):
                continue
            escaped = r"\s+".join(re.escape(word) for word in alias.split())
            pattern = rf"(?<![\w+#]){escaped}(?![\w+#])"
            for match in re.finditer(pattern, text, flags=re.IGNORECASE):
                if term.match_case and match.group() != alias:
                    continue
                if alias in {"C", "R", "Go"}:
                    # A grade C, an initial R, or 'go to the office' is not evidence.
                    context = text[max(0, match.start() - 50) : match.end() + 50]
                    if match.group() != alias or not re.search(
                        r"programming|languages?|coding|development|Python|Java|C\+\+|SQL|Golang",
                        context,
                        flags=re.IGNORECASE,
                    ):
                        continue
                yield term, match


def vocabulary_spans(text: str) -> Iterator[SuggestedSkill]:
    """Supplement NER with bounded explicit aliases, never inferred skills."""
    for term, match in alias_matches(text):
        yield SuggestedSkill(
            start_char=match.start(),
            end_char=match.end(),
            surface=match.group(),
            skill_id=term.id,
            requirement="unclear",
            model_score=None,
            entity_label=term.category,
            origin="taxonomy_match",
        )


def _chunks(text: str) -> Iterator[tuple[int, str]]:
    """Overlapping bounded windows retain source offsets and reduce truncation."""
    words = list(re.finditer(r"\S+", text))
    for index in range(0, len(words), 140):
        last = min(index + 160, len(words))
        start = words[index].start()
        yield start, text[start : words[last - 1].end()]
        if last == len(words):
            break


def propose_spans(
    text: str, predictor: Predictor, *, threshold: float, include_vocabulary: bool = True
) -> tuple[list[SuggestedSkill], Counter[str]]:
    """Validate exact offsets, merge window duplicates and resolve overlaps."""
    proposals: dict[tuple[int, int], SuggestedSkill] = {}
    counts: Counter[str] = Counter()
    for offset, chunk in _chunks(text):
        for entity in predictor(chunk):
            counts["raw_predictions"] += 1
            try:
                start, end = int(entity["start"]), int(entity["end"])
                score = float(entity["score"])
                surface = entity["text"]
                if (
                    not 0 <= start < end <= len(chunk)
                    or not isinstance(surface, str)
                    or not surface.strip()
                    or chunk[start:end] != surface
                    or not threshold <= score <= 1
                ):
                    raise ValueError("Invalid model span")
                skill_id = ALIASES.get(_normalise(surface))
                suggestion = SuggestedSkill(
                    start_char=offset + start,
                    end_char=offset + end,
                    surface=surface,
                    skill_id=skill_id,
                    unmapped_label=None if skill_id else surface,
                    requirement="unclear",
                    model_score=score,
                    entity_label=str(entity["label"]),
                )
            except (KeyError, TypeError, ValueError):
                counts["rejected_invalid_predictions"] += 1
                continue
            key = (suggestion.start_char, suggestion.end_char)
            if key not in proposals or score > (proposals[key].model_score or 0):
                proposals[key] = suggestion
    for suggestion in vocabulary_spans(text) if include_vocabulary else ():
        key = (suggestion.start_char, suggestion.end_char)
        if key not in proposals:
            proposals[key] = suggestion
            counts["vocabulary_candidates"] += 1
    selected: list[SuggestedSkill] = []
    for row in sorted(
        proposals.values(),
        key=lambda row: (
            row.skill_id is None,
            -(row.end_char - row.start_char),
            -(row.model_score or 0),
            row.start_char,
        ),
    ):
        if any(
            row.start_char < other.end_char and other.start_char < row.end_char
            for other in selected
        ):
            counts["overlapping_predictions_omitted"] += 1
            continue
        selected.append(row)
    selected.sort(key=lambda row: row.start_char)
    return selected, counts


def generate_suggestions(
    vacancies_path: Path,
    output_path: Path,
    *,
    model_id: str = DEFAULT_MODEL,
    threshold: float = 0.4,
    overwrite: bool = False,
    predictor: Predictor | None = None,
    model_revision: str | None = None,
    partition: Literal["development", "train_pool"] | None = None,
) -> dict[str, object]:
    """Run local inference on eligible roles and freeze five blind pilot roles."""
    if not 0 < threshold < 1:
        raise ValueError("threshold must be between zero and one")
    labels_path = vacancies_path.parent.parent / "annotations" / "skill_labels.jsonl"
    if output_path.resolve() in {
        vacancies_path.resolve(),
        labels_path.resolve(),
        labels_path.with_name("train_skill_labels.jsonl").resolve(),
    }:
        raise ValueError("Suggestions output must differ from the canonical input")
    manifest_path = output_path.with_suffix(f"{output_path.suffix}.manifest.json")
    if not overwrite and (output_path.exists() or manifest_path.exists()):
        raise ValueError("Suggestions already exist; use --force for a new run")
    vacancies = [
        row
        for row in read_jsonl(vacancies_path, CanonicalVacancy)
        if row.tech_relevance == "yes"
        and row.partition != "holdout"
        and row.exact_duplicate_of is None
        and (partition is None or row.partition == partition)
    ]
    vacancies.sort(key=lambda row: (row.source_message_index, row.source_start_line))
    if len({row.vacancy_key for row in vacancies}) != len(vacancies):
        raise ValueError("Canonical input has duplicate vacancy keys")
    for row in vacancies:
        if hashlib.sha256(row.description_text.encode()).hexdigest() != row.source_text_hash:
            raise ValueError("Canonical source hash is invalid")
    if not vacancies:
        raise ValueError("No verified tech vacancies are available")
    if output_path.exists():
        old_rows = read_jsonl(output_path, SkillSuggestionSet)
        pilot_keys = {row.vacancy_key for row in old_rows if row.blind_pilot}
        if pilot_keys - {row.vacancy_key for row in vacancies}:
            raise ValueError("A frozen blind pilot role is missing from the canonical dataset")
    else:
        pilot_keys = {row.vacancy_key for row in vacancies[:5]}
    package_version = "injected-test-predictor"
    if predictor is None:
        print("Loading the local GLiNER checkpoint (first run downloads weights)…", file=sys.stderr)
        try:
            gliner = importlib.import_module("gliner")
            hub = importlib.import_module("huggingface_hub")
        except ImportError as error:
            raise ValueError("Install the suggestions extra: make install-suggestions") from error
        snapshot = Path(hub.snapshot_download(repo_id=model_id, revision=model_revision or "main"))
        model_revision = snapshot.name
        model = gliner.GLiNER.from_pretrained(str(snapshot), map_location="cpu")
        model.eval()
        package_version = importlib.metadata.version("gliner")

        def predict(text: str) -> list[dict[str, Any]]:
            result: list[dict[str, Any]] = model.predict_entities(
                text, ENTITY_LABELS, threshold=threshold
            )
            return result

        predictor = predict
    if model_revision is None:
        raise ValueError("A resolved model revision is required")
    counts: Counter[str] = Counter()
    rows: list[SkillSuggestionSet] = []
    generated_at = utc_now().isoformat()
    run_id = str(uuid4())
    print(f"Generating proposals for {len(vacancies)} verified tech roles…", file=sys.stderr)
    for vacancy in vacancies:
        spans, span_counts = propose_spans(vacancy.description_text, predictor, threshold=threshold)
        counts.update(span_counts)
        counts["suggested_spans"] += len(spans)
        counts["mapped_spans"] += sum(row.skill_id is not None for row in spans)
        counts["vocabulary_spans"] += sum(row.origin == "taxonomy_match" for row in spans)
        counts["roles_without_suggestions"] += not spans
        rows.append(
            SkillSuggestionSet(
                vacancy_key=vacancy.vacancy_key,
                source_text_hash=vacancy.source_text_hash,
                run_id=run_id,
                model_id=model_id,
                model_revision=model_revision,
                generated_at=generated_at,
                threshold=threshold,
                blind_pilot=vacancy.vacancy_key in pilot_keys,
                suggestions=spans,
            )
        )
    write_jsonl(output_path, rows)
    manifest: dict[str, object] = {
        "schema_version": "skill-suggestions-manifest/v1",
        "taxonomy_version": TAXONOMY_VERSION,
        "partition": partition,
        "run_id": run_id,
        "generated_at": generated_at,
        "model_id": model_id,
        "model_revision": model_revision,
        "gliner_version": package_version,
        "entity_labels": ENTITY_LABELS,
        "threshold": threshold,
        "input_sha256": sha256_file(vacancies_path),
        "output_sha256": sha256_file(output_path),
        "roles": len(rows),
        "blind_pilot_roles": len(pilot_keys),
        "counts": dict(counts),
        "interpretation": (
            "Model and vocabulary proposals are unverified. Only model proposals have scores; "
            "these are not calibrated accuracy probabilities. "
            "Requirement is left unclear for human review. "
            "Blind pilot predictions stay hidden in API."
        ),
    }
    write_json(manifest_path, manifest)
    return {"suggestions_file": str(output_path), **manifest}
