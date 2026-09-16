"""Explainable baseline for splitting email digests into vacancy candidates."""

from __future__ import annotations

import re
from dataclasses import dataclass
from hashlib import sha256

from skillgap.preprocessing.models import (
    ReviewIssue,
    StagedEmailAlertInput,
    VacancyCandidate,
)

NUMBERED_HEADING_PATTERN = re.compile(
    r"^\s*(?:(?:job|vacancy|position)\s*)?(?:#\s*)?\d{1,2}\s*[.):\-]\s*(.+?)\s*$",
    re.IGNORECASE,
)
LABELLED_HEADING_PATTERN = re.compile(
    r"^\s*(?:job\s+title|position|role|vacancy|career\s+opportunity)\s*[:\-]\s*(.+?)\s*$",
    re.IGNORECASE,
)
MARKUP_PATTERN = re.compile(r"^[*_#\s]+|[*_#\s]+$")

SECTION_LABELS = {
    "about us",
    "application",
    "application process",
    "benefits",
    "how to apply",
    "job description",
    "key responsibilities",
    "qualifications",
    "requirements",
    "responsibilities",
    "skills",
}
REQUIREMENT_TERMS = {
    "ability to",
    "bachelor",
    "degree",
    "demonstrated",
    "excellent",
    "experience",
    "knowledge of",
    "must be",
    "proficiency",
    "responsible for",
    "should be",
    "strong communication",
    "years of",
}
REQUIREMENT_CONTEXT = {
    "key responsibilities",
    "minimum requirements",
    "qualifications",
    "requirements",
    "responsibilities",
    "skills required",
}
GENERIC_SUBJECT_TERMS = {
    "career opportunities",
    "job alert",
    "job opportunities",
    "opportunities",
    "weekly jobs",
}


@dataclass(frozen=True)
class Heading:
    line_index: int
    title: str
    method: str


@dataclass(frozen=True)
class SplitAlertResult:
    candidates: list[VacancyCandidate]
    review_issues: list[ReviewIssue]
    used_fallback: bool


def _clean_heading(value: str) -> str:
    return MARKUP_PATTERN.sub("", value).strip(" :-–—\t")


def _near_requirement_section(lines: list[str], line_index: int) -> bool:
    non_empty_seen = 0
    for previous in reversed(lines[max(0, line_index - 6) : line_index]):
        cleaned = _clean_heading(previous).casefold()
        if not cleaned:
            continue
        non_empty_seen += 1
        if cleaned.rstrip(":") in REQUIREMENT_CONTEXT:
            return True
        if non_empty_seen >= 2:
            break
    return False


def _looks_like_title(value: str, *, lines: list[str], line_index: int) -> bool:
    cleaned = _clean_heading(value)
    folded = cleaned.casefold()
    words = cleaned.split()
    if not 3 <= len(cleaned) <= 140 or not 1 <= len(words) <= 18:
        return False
    if not any(character.isalpha() for character in cleaned):
        return False
    if folded.rstrip(":") in SECTION_LABELS:
        return False
    if cleaned.endswith((".", ";", ",")):
        return False
    if any(term in folded for term in REQUIREMENT_TERMS):
        return False
    return not _near_requirement_section(lines, line_index)


def _find_headings(lines: list[str]) -> list[Heading]:
    headings: list[Heading] = []
    for line_index, line in enumerate(lines):
        labelled = LABELLED_HEADING_PATTERN.match(line)
        numbered = NUMBERED_HEADING_PATTERN.match(line)
        if labelled and _looks_like_title(labelled.group(1), lines=lines, line_index=line_index):
            headings.append(
                Heading(line_index, _clean_heading(labelled.group(1)), "labelled_heading")
            )
        elif numbered and _looks_like_title(numbered.group(1), lines=lines, line_index=line_index):
            headings.append(
                Heading(line_index, _clean_heading(numbered.group(1)), "numbered_heading")
            )
    return headings


def _subject_title(subject: str) -> str | None:
    cleaned = re.sub(r"^(?:re|fw|fwd)\s*:\s*", "", subject, flags=re.IGNORECASE).strip()
    if not cleaned or len(cleaned) > 160:
        return None
    folded = cleaned.casefold().strip(" :-")
    if folded in GENERIC_SUBJECT_TERMS:
        return None
    return cleaned


def _normalise_segment(lines: list[str]) -> str:
    text = "\n".join(lines)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _candidate(
    alert: StagedEmailAlertInput,
    *,
    ordinal: int,
    title: str | None,
    description: str,
    method: str,
    base_confidence: float,
    warnings: list[str],
) -> VacancyCandidate:
    text_hash = sha256(description.encode("utf-8")).hexdigest()
    key_source = f"{alert.message_key}|{ordinal}|{title or ''}|{text_hash}"
    candidate_key = sha256(key_source.encode("utf-8")).hexdigest()

    if len(description) < 120:
        warnings.append("short_candidate_text")
        base_confidence -= 0.15
    if title is None:
        warnings.append("no_title_candidate")
        base_confidence -= 0.1
    if alert.links:
        warnings.append("links_are_alert_level")

    review_reasons = {
        "no_explicit_vacancy_boundary",
        "no_title_candidate",
        "short_candidate_text",
        "single_explicit_boundary",
    }
    requires_review = bool(review_reasons.intersection(warnings)) or base_confidence < 0.7

    return VacancyCandidate(
        candidate_key=candidate_key,
        source_message_key=alert.message_key,
        source_message_index=alert.source_message_index,
        source_sent_at=alert.sent_at,
        source_subject=alert.subject,
        vacancy_ordinal=ordinal,
        title_candidate=title,
        description_text=description,
        source_links=alert.links,
        text_hash=text_hash,
        split_method=method,
        confidence=max(0.0, min(1.0, round(base_confidence, 2))),
        requires_review=requires_review,
        warnings=sorted(set(warnings)),
    )


def _review_issue(candidate: VacancyCandidate) -> ReviewIssue:
    reasons = [
        warning
        for warning in candidate.warnings
        if warning
        in {
            "no_explicit_vacancy_boundary",
            "no_title_candidate",
            "short_candidate_text",
            "single_explicit_boundary",
        }
    ]
    issue_source = f"{candidate.candidate_key}|{'|'.join(reasons)}"
    return ReviewIssue(
        issue_key=sha256(issue_source.encode("utf-8")).hexdigest(),
        source_message_key=candidate.source_message_key,
        candidate_key=candidate.candidate_key,
        reason_codes=reasons,
    )


def split_alert(alert: StagedEmailAlertInput) -> SplitAlertResult:
    """Split an alert using conservative headings and flag uncertain fallbacks."""

    lines = alert.text.splitlines()
    headings = _find_headings(lines)
    candidates: list[VacancyCandidate] = []

    if not headings:
        candidate = _candidate(
            alert,
            ordinal=1,
            title=_subject_title(alert.subject),
            description=alert.text,
            method="single_alert_fallback",
            base_confidence=0.45,
            warnings=["no_explicit_vacancy_boundary"],
        )
        candidates.append(candidate)
        used_fallback = True
    else:
        for ordinal, heading in enumerate(headings, start=1):
            start = 0 if ordinal == 1 else heading.line_index
            end = headings[ordinal].line_index if ordinal < len(headings) else len(lines)
            warnings = ["single_explicit_boundary"] if len(headings) == 1 else []
            candidates.append(
                _candidate(
                    alert,
                    ordinal=ordinal,
                    title=heading.title,
                    description=_normalise_segment(lines[start:end]),
                    method=heading.method,
                    base_confidence=0.65 if len(headings) == 1 else 0.8,
                    warnings=warnings,
                )
            )
        used_fallback = False

    issues = [_review_issue(candidate) for candidate in candidates if candidate.requires_review]
    return SplitAlertResult(
        candidates=candidates, review_issues=issues, used_fallback=used_fallback
    )
