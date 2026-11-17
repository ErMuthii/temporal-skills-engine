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
STARRED_LINE_PATTERN = re.compile(r"^\s*(?:>\s*)?(\*{1,2})([^*\n]+)\1\s*$")
INLINE_URL_PATTERN = re.compile(r"<https?://[^>]+>", re.IGNORECASE)
BOUNDARY_VERSION = "company-role/v2"
ROLE_WORD_PATTERN = re.compile(
    r"\b(?:engineer|developer|analyst|manager|officer|intern|internship|assistant|"
    r"specialist|administrator|architect|consultant|designer|technician|scientist|"
    r"accountant|coordinator|director|associate|lead|executive|trainee)\b",
    re.IGNORECASE,
)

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
    "minimum qualifications",
    "required qualifications",
    "job requirements",
    "apply now",
    "apply here",
    "internships",
    "experienced hire roles",
    "minimum requirements",
    "technical skills",
    "required skills",
}
NON_ROLE_PREFIXES = (
    "application deadline",
    "application link",
    "apply here",
    "send your",
    "see attached",
    "closing date",
    "deadline",
    "email",
    "direct line",
    "enquiries",
)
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
    if folded.rstrip(":;") in SECTION_LABELS or folded.startswith(NON_ROLE_PREFIXES):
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


def _starred_text(line: str) -> str | None:
    match = STARRED_LINE_PATTERN.match(line)
    if match is None:
        return None
    return re.sub(r"\s+", " ", INLINE_URL_PATTERN.sub("", match.group(2))).strip(" :-–—\t")


def _find_company_role_headings(lines: list[str]) -> list[Heading]:
    """Find a blank-line-delimited starred company followed by a starred role.

    This is a deliberately narrow digest-format rule. A lone bold line, or a
    bold requirement heading, is not enough evidence for a new vacancy.
    """

    headings: list[Heading] = []
    role_lines: set[int] = set()
    company_context = False
    for index, line in enumerate(lines):
        if _clean_heading(line).casefold().rstrip(",:") in {"best", "regards", "kind regards"}:
            break
        company = _starred_text(line)
        if company is None or not 2 <= len(company) <= 140:
            continue
        if company.casefold().rstrip(":;") in SECTION_LABELS or company.casefold().startswith(
            NON_ROLE_PREFIXES
        ):
            continue
        if index in role_lines:
            continue
        # A role title cannot also become the company of a following bold heading.
        if ROLE_WORD_PATTERN.search(company):
            if company_context and _looks_like_title(company, lines=lines, line_index=index):
                following = [
                    _clean_heading(value).casefold().rstrip(":")
                    for value in lines[index + 1 : index + 6]
                    if value.strip()
                ]
                if any(value in REQUIREMENT_CONTEXT for value in following[:2]):
                    headings.append(Heading(index, company, "starred_company_role"))
                    role_lines.add(index)
            continue
        if index > 0 and lines[index - 1].strip():
            continue
        for title_index in range(index + 1, min(index + 5, len(lines))):
            if not lines[title_index].strip():
                continue
            title = _starred_text(lines[title_index])
            if title is None:
                break
            if _looks_like_title(title, lines=lines, line_index=title_index):
                headings.append(Heading(index, title, "starred_company_role"))
                role_lines.add(title_index)
                company_context = True
                break
            break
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
    start_line: int,
    end_line: int,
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
        "heuristic_company_role_boundary",
    }
    requires_review = bool(review_reasons.intersection(warnings)) or base_confidence < 0.7

    return VacancyCandidate(
        candidate_key=candidate_key,
        source_message_key=alert.message_key,
        source_message_index=alert.source_message_index,
        source_sent_at=alert.sent_at,
        source_subject=alert.subject,
        vacancy_ordinal=ordinal,
        source_start_line=start_line,
        source_end_line=end_line,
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
            "heuristic_company_role_boundary",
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
    if not headings:
        headings = _find_company_role_headings(lines)
    candidates: list[VacancyCandidate] = []

    if not headings:
        candidate = _candidate(
            alert,
            ordinal=1,
            start_line=1,
            end_line=max(1, len(lines)),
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
            start = (
                heading.line_index
                if heading.method == "starred_company_role"
                else 0
                if ordinal == 1
                else heading.line_index
            )
            end = headings[ordinal].line_index if ordinal < len(headings) else len(lines)
            warnings = ["single_explicit_boundary"] if len(headings) == 1 else []
            if heading.method == "starred_company_role":
                warnings.append("heuristic_company_role_boundary")
            candidates.append(
                _candidate(
                    alert,
                    ordinal=ordinal,
                    start_line=start + 1,
                    end_line=max(start + 1, end),
                    title=heading.title,
                    description=_normalise_segment(lines[start:end]),
                    method=heading.method,
                    base_confidence=(
                        0.6
                        if heading.method == "starred_company_role"
                        else 0.65
                        if len(headings) == 1
                        else 0.8
                    ),
                    warnings=warnings,
                )
            )
        used_fallback = False

    issues = [_review_issue(candidate) for candidate in candidates if candidate.requires_review]
    return SplitAlertResult(
        candidates=candidates, review_issues=issues, used_fallback=used_fallback
    )
