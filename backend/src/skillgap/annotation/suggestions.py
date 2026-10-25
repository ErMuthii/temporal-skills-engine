"""Batch local GLiNER proposals; human labels are never written here."""

from __future__ import annotations

import functools
import hashlib
import importlib
import importlib.metadata
import re
import sys
from collections import Counter
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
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


COORDINATION_VERSION = "coordination/v1"
MAX_CONJUNCTS = 5
MAX_CONJUNCT_WORDS = 3
MAX_HEAD_WORDS = 2
COORDINATION_WINDOW = 160
_FUNCTION_WORDS = frozenset({"and", "or", "of", "for", "the", "to", "in", "on", "with", "a", "an"})
# A coordinated list never crosses a sentence, bullet or bracket. A full stop counts only
# when followed by whitespace, so "Node.js" and ".NET" do not end a sentence.
_SENTENCE_BREAK = re.compile(r"[;:!?()\[\]•\n]|\.(?=\s)")
_CONJUNCT_TOKEN = re.compile(
    r"(?P<sep>,|&|/|\band/or\b|\band\b|\bor\b)|(?P<word>[\w+#][\w+#.]*(?:-[\w+#.]+)*-?)",
    flags=re.IGNORECASE,
)
_COORDINATORS = frozenset({"and", "or", "&", "/", "and/or"})
_CASE_EXACT = frozenset({"c", "r", "go"})


def _fold(text: str) -> str:
    return " ".join(text.casefold().split())


@dataclass(frozen=True)
class CoordinationIndex:
    """Heads of multi-word aliases and the full aliases they complete."""

    heads: dict[str, re.Pattern[str]]
    aliases: dict[str, tuple[TechnologyTerm, str]]


def coordination_index(terms: Iterable[TechnologyTerm]) -> CoordinationIndex:
    heads: dict[str, re.Pattern[str]] = {}
    aliases: dict[str, tuple[TechnologyTerm, str]] = {}
    for term in terms:
        for alias in [term.name, *term.aliases]:
            words = alias.split()
            if len(words) < 2:
                continue
            aliases.setdefault(_fold(alias), (term, alias))
            for size in range(1, MAX_HEAD_WORDS + 1):
                head, modifier = words[-size:], words[:-size]
                if (
                    not modifier
                    or len(modifier) > MAX_CONJUNCT_WORDS
                    or head[0].casefold() in _FUNCTION_WORDS
                    or modifier[-1].casefold() in _FUNCTION_WORDS
                ):
                    continue
                key = _fold(" ".join(head))
                if key not in heads:
                    escaped = r"\s+".join(re.escape(word) for word in head)
                    heads[key] = re.compile(
                        rf"(?<![\w+#]){escaped}(?![\w+#])", flags=re.IGNORECASE
                    )
    return CoordinationIndex(heads=heads, aliases=aliases)


@functools.cache
def default_coordination_index() -> CoordinationIndex:
    return coordination_index(TECHNOLOGY_TERMS)


def _resolve(
    index: CoordinationIndex, words: list[str], final: str, head: str
) -> tuple[TechnologyTerm, str] | None:
    """The term an elided conjunct names when completed by the shared head."""
    if words[-1].endswith("-"):
        # "front- and back-end development": borrow what follows the final conjunct's hyphen.
        if "-" not in final:
            return None
        phrase = [*words[:-1], words[-1] + final.split("-", 1)[1]]
    else:
        phrase = words
    candidate = " ".join([*phrase, *head.split()])
    found = index.aliases.get(_fold(candidate))
    if found is None:
        return None
    term, alias = found
    exact = term.match_case or (len(phrase) == 1 and phrase[0].casefold() in _CASE_EXACT)
    if exact and candidate != " ".join(alias.split()):
        return None
    return found


def coordinated_matches(
    text: str, index: CoordinationIndex
) -> Iterator[tuple[TechnologyTerm, int, int]]:
    """Elided conjuncts of a shared head, e.g. "relational" in "relational or document
    databases".

    Only right-ellipsis is read, and a span is emitted only when the conjunct plus the shared
    head is itself a listed alias, so "Python and Java developers" yields nothing. The span
    covers the conjunct alone (without a suspended hyphen), keeping evidence contiguous.
    """
    folded_text = _fold(text)
    safe_prefilter = "ı" not in text
    seen: set[tuple[str, int, int]] = set()
    for key, pattern in index.heads.items():
        if safe_prefilter and key.isascii() and key not in folded_text:
            continue
        for head in pattern.finditer(text):
            window_start = max(0, head.start() - COORDINATION_WINDOW)
            left = text[window_start : head.start()]
            breaks = list(_SENTENCE_BREAK.finditer(left))
            if breaks:
                window_start += breaks[-1].end()
                left = text[window_start : head.start()]
            tokens = [
                (
                    "sep" if match.group("sep") else "word",
                    match.group(),
                    match.start() + window_start,
                    match.end() + window_start,
                )
                for match in _CONJUNCT_TOKEN.finditer(left)
            ]
            # The final conjunct must touch the head and follow a coordinator.
            if not tokens or tokens[-1][0] != "word" or text[tokens[-1][3] : head.start()].strip():
                continue
            position = len(tokens)
            final_size = 0
            for size in range(1, MAX_CONJUNCT_WORDS + 1):
                block = tokens[position - size : position] if position - size >= 0 else []
                if len(block) < size or any(kind != "word" for kind, *_ in block):
                    break
                before = tokens[position - size - 1] if position - size - 1 >= 0 else None
                if (
                    before is not None
                    and before[0] == "sep"
                    and before[1].casefold() in _COORDINATORS
                ):
                    final_size = size
                    break
            if not final_size:
                continue
            final_word = tokens[position - 1][1]
            position -= final_size
            conjuncts = 1
            while position > 0 and conjuncts < MAX_CONJUNCTS:
                # Skip a separator run such as ", and".
                while position > 0 and tokens[position - 1][0] == "sep":
                    position -= 1
                words_end = position
                while (
                    position > 0
                    and tokens[position - 1][0] == "word"
                    and words_end - position < MAX_CONJUNCT_WORDS
                ):
                    position -= 1
                run = tokens[position:words_end]
                if not run:
                    break
                chosen = None
                for size in range(len(run), 0, -1):
                    words = [word for _, word, *_ in run[-size:]]
                    if words[0].casefold() in _FUNCTION_WORDS:
                        continue
                    found = _resolve(index, words, final_word, head.group())
                    if found is not None:
                        chosen = (size, found)
                        break
                bounded_size = None
                for size in range(1, len(run) + 1):
                    start_at = words_end - size
                    if start_at == 0 or tokens[start_at - 1][0] == "sep":
                        bounded_size = size
                        break
                if chosen is not None:
                    size, (term, _alias) = chosen
                    first, last = run[-size], run[-1]
                    end = last[3] - 1 if last[1].endswith("-") else last[3]
                    identity = (term.id, first[2], end)
                    if identity not in seen:
                        seen.add(identity)
                        yield term, first[2], end
                    size_used = size
                elif bounded_size is not None:
                    size_used = bounded_size
                else:
                    break
                position = words_end - size_used
                if position == 0 or tokens[position - 1][0] != "sep":
                    break
                conjuncts += 1


def vocabulary_spans(text: str, *, coordination: bool = True) -> Iterator[SuggestedSkill]:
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
    if not coordination:
        return
    for term, start, end in coordinated_matches(text, default_coordination_index()):
        yield SuggestedSkill(
            start_char=start,
            end_char=end,
            surface=text[start:end],
            skill_id=term.id,
            requirement="unclear",
            model_score=None,
            entity_label=term.category,
            origin="coordination_match",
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
    text: str,
    predictor: Predictor,
    *,
    threshold: float,
    include_vocabulary: bool = True,
    coordination: bool = True,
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
    for suggestion in (
        vocabulary_spans(text, coordination=coordination) if include_vocabulary else ()
    ):
        key = (suggestion.start_char, suggestion.end_char)
        if key not in proposals:
            proposals[key] = suggestion
            counts[
                "coordination_candidates"
                if suggestion.origin == "coordination_match"
                else "vocabulary_candidates"
            ] += 1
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
