"""Private, source-bound skill-span annotations for canonical tech vacancies."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from threading import Lock
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from skillgap.annotation.dataset import CanonicalVacancy, SplitAssignment
from skillgap.annotation.io import read_jsonl, write_jsonl
from skillgap.annotation.taxonomy import SKILL_IDS, TAXONOMY_VERSION
from skillgap.ingestion.manifest import sha256_file, utc_now

_save_lock = Lock()


class SkillMention(BaseModel):
    """A half-open Unicode-codepoint span in canonical description_text."""

    model_config = ConfigDict(extra="forbid", strict=True)

    start_char: int = Field(ge=0)
    end_char: int = Field(gt=0)
    surface: str = Field(min_length=1)
    skill_id: str | None = None
    unmapped_label: str | None = None
    requirement: Literal["required", "preferred", "mentioned", "unclear"]

    @model_validator(mode="after")
    def check_mapping(self) -> SkillMention:
        if self.end_char <= self.start_char:
            raise ValueError("Skill span end must follow its start")
        if (self.skill_id is None) == (self.unmapped_label is None):
            raise ValueError("Choose either a mapped skill ID or an unmapped label")
        if self.skill_id is not None and self.skill_id not in SKILL_IDS:
            raise ValueError("Skill ID is not in the versioned local taxonomy")
        if self.unmapped_label is not None and not self.unmapped_label.strip():
            raise ValueError("Unmapped label cannot be blank")
        return self


class SkillAnnotation(BaseModel):
    """One completed or deferred human judgement for a verified tech role."""

    model_config = ConfigDict(extra="forbid", strict=True)

    schema_version: Literal["skill-annotation/v1"] = "skill-annotation/v1"
    # The vocabulary the skill IDs were validated against, not a fixed release.
    taxonomy_version: str = Field(
        default_factory=lambda: TAXONOMY_VERSION, pattern=r"^local-skills/"
    )
    vacancy_key: str
    source_text_hash: str
    annotated_at: str
    decision: Literal["annotated", "no_explicit_skills", "deferred"]
    mentions: list[SkillMention]
    review_method: Literal["manual", "assisted"] = "manual"
    suggestion_run_id: str | None = None

    @model_validator(mode="after")
    def check_decision_and_spans(self) -> SkillAnnotation:
        if (self.review_method == "assisted") != bool(self.suggestion_run_id):
            raise ValueError("Assisted review needs a suggestion run ID")
        if (self.decision == "annotated") != bool(self.mentions):
            raise ValueError("Annotated needs mentions; other decisions need none")
        previous_end = 0
        for mention in self.mentions:
            if mention.start_char < previous_end:
                raise ValueError("Skill spans must be ordered and non-overlapping")
            previous_end = mention.end_char
        return self


class SuggestedSkill(SkillMention):
    """An unverified model or vocabulary proposal; only model spans have scores."""

    model_score: float | None = Field(default=None, ge=0, le=1)
    entity_label: str
    origin: Literal["model", "taxonomy_match", "coordination_match"] = "model"


class SkillSuggestionSet(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    schema_version: Literal["skill-suggestions/v1"] = "skill-suggestions/v1"
    # The vocabulary the skill IDs were validated against, not a fixed release.
    taxonomy_version: str = Field(
        default_factory=lambda: TAXONOMY_VERSION, pattern=r"^local-skills/"
    )
    vacancy_key: str
    source_text_hash: str
    run_id: str
    model_id: str
    model_revision: str
    generated_at: str
    threshold: float = Field(gt=0, lt=1)
    blind_pilot: bool
    suggestions: list[SuggestedSkill]


class InvalidSkillAnnotation(ValueError):
    """The label does not match its frozen canonical source span."""


class SkillReviewRepository:
    """Use ignored local JSONL; source text is read from the canonical dataset."""

    def __init__(
        self, data_root: Path, queue: Literal["development", "train_pool"] | None = None
    ) -> None:
        self.queue = queue
        self.data_root = data_root
        self.vacancies_path = data_root / "processed" / "canonical_vacancies.jsonl"
        prefix = "train_" if queue == "train_pool" else ""
        self.labels_path = data_root / "annotations" / f"{prefix}skill_labels.jsonl"
        self.suggestions_path = data_root / "annotations" / f"{prefix}skill_suggestions.jsonl"
        self.label_paths = [self.labels_path]
        self.suggestion_paths = [self.suggestions_path]
        if queue is None:
            self.label_paths.append(data_root / "annotations" / "train_skill_labels.jsonl")
            self.suggestion_paths.append(
                data_root / "annotations" / "train_skill_suggestions.jsonl"
            )

    def _proposals(self) -> list[SkillSuggestionSet]:
        rows = [
            row
            for path in self.suggestion_paths
            if path.exists()
            for row in read_jsonl(path, SkillSuggestionSet)
        ]
        if len({row.vacancy_key for row in rows}) != len(rows):
            raise ValueError("Duplicate suggestion vacancy keys")
        return rows

    def _suggestion_record(self, vacancy_key: str) -> SkillSuggestionSet | None:
        rows = self._proposals()
        return next((row for row in rows if row.vacancy_key == vacancy_key), None)

    def suggestions(self, vacancy_key: str) -> dict[str, object]:
        vacancies, _labels = self._checked()
        vacancy = vacancies.get(vacancy_key)
        if vacancy is None:
            raise KeyError("Vacancy is not in the skill review queue")
        row = self._suggestion_record(vacancy_key)
        if row is None:
            return {"state": "missing"}
        if row.blind_pilot:
            return {"state": "blind_pilot"}
        if row.source_text_hash != vacancy.source_text_hash:
            return {"state": "stale"}
        previous_end = 0
        for mention in row.suggestions:
            span = vacancy.description_text[mention.start_char : mention.end_char]
            if span != mention.surface or mention.start_char < previous_end:
                raise ValueError("Suggestion spans do not match canonical source text")
            previous_end = mention.end_char
        return {"state": "available", "proposal": row.model_dump(mode="json")}

    def _vacancies(self) -> dict[str, CanonicalVacancy]:
        rows = read_jsonl(self.vacancies_path, CanonicalVacancy)
        eligible = [
            row
            for row in rows
            if row.tech_relevance == "yes"
            and row.partition != "holdout"
            and row.exact_duplicate_of is None
            and (self.queue is None or row.partition == self.queue)
        ]
        result = {row.vacancy_key: row for row in eligible}
        if len(result) != len(eligible):
            raise ValueError("Canonical dataset contains duplicate vacancy keys")
        for row in eligible:
            actual_hash = hashlib.sha256(row.description_text.encode("utf-8")).hexdigest()
            if actual_hash != row.source_text_hash:
                raise ValueError("Canonical vacancy text differs from its source hash")
        if self.queue == "train_pool":
            split_path = self.data_root / "annotations" / "frozen_alert_split.jsonl"
            manifest = json.loads(
                split_path.with_suffix(".jsonl.manifest.json").read_text(encoding="utf-8")
            )
            if manifest.get("split_sha256") != sha256_file(split_path):
                raise ValueError("Frozen training split checksum changed")
            assignments = {row.message_key: row for row in read_jsonl(split_path, SplitAssignment)}
            for row in eligible:
                assignment = assignments.get(row.source_message_key)
                if assignment is None or (
                    assignment.partition != "train_pool"
                    or assignment.source_content_hash != row.source_content_hash
                    or assignment.source_message_index != row.source_message_index
                ):
                    raise ValueError("Training role differs from its frozen source partition")
        return result

    def _labels(self) -> dict[str, SkillAnnotation]:
        rows = [
            row
            for path in self.label_paths
            if path.exists()
            for row in read_jsonl(path, SkillAnnotation)
        ]
        result = {row.vacancy_key: row for row in rows}
        if len(result) != len(rows):
            raise ValueError("Skill labels contain duplicate vacancy keys")
        return result

    def _checked(self) -> tuple[dict[str, CanonicalVacancy], dict[str, SkillAnnotation]]:
        vacancies = self._vacancies()
        labels = self._labels()
        if set(labels) - vacancies.keys():
            raise ValueError("Skill label refers to a role no longer eligible for review")
        for path in self.label_paths:
            if path.exists():
                expected = "train_pool" if path.name.startswith("train_") else "development"
                if any(
                    vacancies[row.vacancy_key].partition != expected
                    for row in read_jsonl(path, SkillAnnotation)
                ):
                    raise ValueError("Skill label is stored in the wrong partition queue")
        for key, label in labels.items():
            vacancy = vacancies[key]
            if label.source_text_hash != vacancy.source_text_hash:
                raise ValueError("Skill label refers to changed vacancy text")
            for mention in label.mentions:
                source_span = vacancy.description_text[mention.start_char : mention.end_char]
                if source_span != mention.surface:
                    raise ValueError("Stored skill span differs from canonical vacancy text")
        return vacancies, labels

    def status(self) -> dict[str, int]:
        vacancies, labels = self._checked()
        return {
            "total": len(vacancies),
            "annotated": sum(row.decision == "annotated" for row in labels.values()),
            "no_explicit_skills": sum(
                row.decision == "no_explicit_skills" for row in labels.values()
            ),
            "deferred": sum(row.decision == "deferred" for row in labels.values()),
            "pending": len(vacancies) - len(labels),
        }

    def _payload(
        self, vacancy: CanonicalVacancy, label: SkillAnnotation | None
    ) -> dict[str, object]:
        suggestion_row = self._suggestion_record(vacancy.vacancy_key)
        return {
            "vacancy_key": vacancy.vacancy_key,
            "source_message_index": vacancy.source_message_index,
            "title": vacancy.title,
            "description_text": vacancy.description_text,
            "observed_at": vacancy.observed_at,
            "market_scope_basis": vacancy.market_scope_basis,
            "partition": vacancy.partition,
            "label": label,
            "blind_pilot": bool(suggestion_row and suggestion_row.blind_pilot),
            "suggestions_available": bool(
                suggestion_row
                and not suggestion_row.blind_pilot
                and suggestion_row.source_text_hash == vacancy.source_text_hash
            ),
        }

    def next_item(self) -> dict[str, object] | None:
        vacancies, labels = self._checked()
        for vacancy in sorted(
            vacancies.values(), key=lambda row: (row.source_message_index, row.source_start_line)
        ):
            if vacancy.vacancy_key not in labels:
                return self._payload(vacancy, None)
        return None

    def get_item(self, vacancy_key: str) -> dict[str, object] | None:
        vacancies, labels = self._checked()
        vacancy = vacancies.get(vacancy_key)
        return self._payload(vacancy, labels.get(vacancy_key)) if vacancy else None

    def labelled_items(self) -> list[dict[str, object]]:
        vacancies, labels = self._checked()
        return [
            {
                "vacancy_key": key,
                "source_message_index": vacancies[key].source_message_index,
                "title": vacancies[key].title,
                "decision": label.decision,
            }
            for key, label in labels.items()
        ]

    def save(
        self,
        vacancy_key: str,
        decision: Literal["annotated", "no_explicit_skills", "deferred"],
        mentions: list[SkillMention],
        *,
        replace: bool = False,
        review_method: Literal["manual", "assisted"] = "manual",
        suggestion_run_id: str | None = None,
    ) -> SkillAnnotation:
        with _save_lock:
            if self.queue is None and any(
                row.partition == "train_pool" for row in self._vacancies().values()
            ):
                raise InvalidSkillAnnotation("Select an explicit review queue before saving")
            vacancies, labels = self._checked()
            vacancy = vacancies.get(vacancy_key)
            if vacancy is None:
                raise KeyError("Vacancy is not in the verified tech review queue")
            if vacancy_key in labels and not replace:
                raise FileExistsError("This vacancy already has a skill label")
            if review_method == "assisted":
                proposal = self._suggestion_record(vacancy_key)
                if (
                    proposal is None
                    or proposal.blind_pilot
                    or proposal.source_text_hash != vacancy.source_text_hash
                    or proposal.run_id != suggestion_run_id
                ):
                    raise InvalidSkillAnnotation(
                        "Assisted review needs current allowed suggestions"
                    )
            annotation = SkillAnnotation(
                vacancy_key=vacancy_key,
                source_text_hash=vacancy.source_text_hash,
                annotated_at=utc_now().isoformat(),
                decision=decision,
                mentions=mentions,
                review_method=review_method,
                suggestion_run_id=suggestion_run_id,
            )
            for mention in annotation.mentions:
                source_span = vacancy.description_text[mention.start_char : mention.end_char]
                if source_span != mention.surface:
                    raise InvalidSkillAnnotation("Skill span does not match the source text")
            labels[vacancy_key] = annotation
            write_jsonl(self.labels_path, list(labels.values()))
            return annotation
