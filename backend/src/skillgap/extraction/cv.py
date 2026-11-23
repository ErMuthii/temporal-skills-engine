"""Propose skills from a CV using the batch vocabulary and CV-specific evidence rules.

Proposals only: nothing here is saved, and the student confirms each skill before it joins
their profile. When the fine-tuned model has read the CV too, its spans confirm dictionary
matches, add vocabulary skills written in a form the dictionary missed (a plural, a version
number), and list names the vocabulary does not track; those are shown, never counted.
"""

import re
from collections import defaultdict
from typing import Any

from skillgap.annotation.suggestions import alias_matches, coordinated_matches, coordination_index
from skillgap.annotation.taxonomy import TechnologyTerm, TechnologyVocabulary
from skillgap.extraction.model_spans import clean_surface, distinctive, group_key
from skillgap.market.statistics import excerpt_bounds
from skillgap.preprocessing.cv import mask_cv_text, repair_layout, section_at, split_sections

MAX_CV_CHARACTERS = 50_000
MENTIONS_PER_SKILL = 3
DIRECT_SECTIONS = frozenset({"skills", "experience", "projects", "certifications"})
UNTRACKED_SHOWN = 12
WEAK_EVIDENCE = re.compile(
    r"\b(?:exposure to|familiar(?:ity)? with|aware(?:ness)? of|interest(?:ed)? in|"
    r"want to learn|(?:currently|still) learning|coursework|plan(?:ning)? to (?:learn|use)|"
    r"no (?:prior )?experience (?:with|in)|never used|"
    r"featuring professionals (?:in|across)|panel (?:on|about))\b",
    re.IGNORECASE,
)
FOUNDATIONS = re.compile(
    r"^\s*(?:\(\s*)?(?:foundational|foundations|beginner|introductory)\b", re.IGNORECASE
)
CLAUSE_BREAK = re.compile(r"[;!?]|\.(?=\s|$)")
# Reviewed names from the market LLM vocabulary. The CV layer maps them to the
# existing batch IDs, which are also used for profile, gap and role calculations.
REVIEWED_OBSERVED_NAMES = frozenset({
    "active directory", "airflow", "ansible", "aws cloud", "bert", "cloudflare",
    "data structures & algorithms", "docker compose", "esp32", "ethical hacking",
    "fortianalyzer", "fortigate", "fortimail", "fortisiem", "fortiauthenticator",
    "fortiweb", "gitops", "make", "network monitoring", "network security",
    "opentelemetry", "react native", "redis", "scada systems", "spacy",
    "supabase", "unit testing", "workstation provisioning",
})
MAKE_CONTEXT = re.compile(r"\b(?:GNU|makefiles?|build tool|make targets?)\b", re.IGNORECASE)
SKILL_LIST_END = re.compile(r"\s*(?:[,/|]|$)")


def prepare_cv_text(raw_text: str) -> str:
    """The repaired text every offset refers to; the CV model reads exactly this."""
    text = repair_layout(raw_text)
    if not text.strip():
        raise ValueError("No text was found in this CV")
    if len(text) > MAX_CV_CHARACTERS:
        raise ValueError(f"CV text is limited to {MAX_CV_CHARACTERS:,} characters")
    return text


def _name_variants(name: str) -> list[str]:
    """Forms a model span may take for a listed name: as written, singular, without a version."""
    key = group_key(name)
    variants = [key]
    if len(key) > 3 and key.endswith("s") and not key.endswith("ss"):
        variants.append(key[:-1])
    unversioned = re.sub(r"\s*v?\d+(\.\d+)*$", "", key)
    if unversioned and unversioned != key:
        variants.append(unversioned)
    return variants


def _reviewed(term: TechnologyTerm) -> bool:
    return not term.id.startswith("llm-") or group_key(term.name) in REVIEWED_OBSERVED_NAMES


def _clause(text: str, start: int, end: int) -> tuple[str, str]:
    line_start = text.rfind("\n", 0, start) + 1
    line_end = text.find("\n", end)
    if line_end == -1:
        line_end = len(text)
    before = CLAUSE_BREAK.split(text[line_start:start].rsplit("\x00", 1)[-1])[-1]
    after = CLAUSE_BREAK.split(text[end:line_end].split("\x00", 1)[0], maxsplit=1)[0]
    return before, after


def _valid_match(term: TechnologyTerm, text: str, start: int, end: int, section: str) -> bool:
    if "\x00" in text[start:end]:
        return False
    if group_key(term.name) != "make":
        return True
    surface = text[start:end]
    if surface.casefold() == "gnu make":
        return True
    before, after = _clause(text, start, end)
    return surface == "Make" and (
        MAKE_CONTEXT.search(before + " " + after) is not None
        or (section == "skills" and SKILL_LIST_END.match(after) is not None)
    )


def _direct_evidence(text: str, start: int, end: int, section: str) -> bool:
    if section not in DIRECT_SECTIONS:
        return False
    before, after = _clause(text, start, end)
    return not (
        WEAK_EVIDENCE.search(before) or before.lstrip().casefold().startswith("learning ")
        or FOUNDATIONS.match(after)
    )


def _excerpt(text: str, start: int, end: int) -> str:
    left, right = excerpt_bounds(text, start, end, radius=60)
    return " ".join(text[left:right].replace("\x00", " ").split())


def _label_index(terms: dict[str, TechnologyTerm]) -> dict[str, str]:
    index: dict[str, str] = {}
    for term in terms.values():
        for label in (term.name, *term.aliases):
            index.setdefault(group_key(label), term.id)
    return index


def _match_term(
    surface: str, index: dict[str, str], terms: dict[str, TechnologyTerm]
) -> str | None:
    for variant in _name_variants(surface):
        skill_id = index.get(variant)
        if skill_id is None:
            continue
        term = terms[skill_id]
        # Case-sensitive names ("Go", "R", "Word") need their listed spelling, as in matching.
        if term.match_case and surface not in (term.name, *term.aliases):
            return None
        return skill_id
    return None


def detect_skills(
    raw_text: str,
    vocabulary: TechnologyVocabulary,
    known_ids: list[str],
    *,
    coordination: bool = False,
    model_spans: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """`coordination` should follow the batch: CV matching mirrors how its postings were read.

    `model_spans` are the CV model's spans over `prepare_cv_text(raw_text)`, or None when the
    model did not run.
    """
    text = prepare_cv_text(raw_text)
    sections = split_sections(text)
    searchable = mask_cv_text(text, sections)
    # Prefer the reviewed canonical ID when an observed phrase has the same span.
    reviewed = (term for term in vocabulary.terms if _reviewed(term))
    terms = {
        term.id: term for term in sorted(reviewed, key=lambda term: term.id.startswith("llm-"))
    }
    # Longest match wins and overlaps are dropped, as in market dictionary extraction,
    # so "AWS Lambda" is not also counted as "AWS".
    matches = [
        (term.id, match.start(), match.end())
        for term, match in alias_matches(searchable, terms.values())
    ]
    if coordination:
        # "unit and integration testing": the elided conjunct, as in batch extraction.
        contiguous = {(start, end) for _, start, end in matches}
        coordinated = coordinated_matches(searchable, coordination_index(terms.values()))
        matches += [
            (term.id, start, end)
            for term, start, end in coordinated
            if (start, end) not in contiguous
        ]
    selected: list[tuple[str, int, int]] = []
    for skill_id, start, end in sorted(matches, key=lambda row: (row[1] - row[2], row[1])):
        if not _valid_match(terms[skill_id], searchable, start, end, section_at(sections, start)):
            continue
        if not any(start < row[2] and row[1] < end for row in selected):
            selected.append((skill_id, start, end))
    found_by: dict[str, set[str]] = defaultdict(set)
    for skill_id, _, _ in selected:
        found_by[skill_id].add("dictionary")
    untracked: dict[str, dict[str, Any]] = {}
    model_added: list[tuple[str, int, int]] = []
    index = _label_index(terms)
    for span in model_spans or []:
        start, end = span["start"], span["end"]
        if not (0 <= start < end <= len(text)) or "\x00" in searchable[start:end]:
            continue
        overlapping = [row for row in selected + model_added if start < row[2] and row[1] < end]
        if overlapping:
            for skill_id, _, _ in overlapping:
                found_by[skill_id].add("model")
            continue
        surface = clean_surface(text[start:end])
        if surface is None:
            continue
        matched = _match_term(surface, index, terms)
        section = section_at(sections, start)
        if matched is not None:
            if not _valid_match(terms[matched], searchable, start, end, section):
                continue
            model_added.append((matched, start, end))
            found_by[matched].add("model")
        elif distinctive(surface):
            key = group_key(surface)
            if key not in untracked or span["score"] > untracked[key]["score"]:
                untracked[key] = {
                    "name": surface, "section": section,
                    "score": span["score"],
                    "excerpt": _excerpt(searchable, start, end),
                }
    mentions: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for skill_id, start, end in selected + model_added:
        section = section_at(sections, start)
        mentions[skill_id].append({
            "surface": text[start:end],
            "section": section,
            "start_char": start,
            "end_char": end,
            "excerpt": _excerpt(searchable, start, end),
            "direct": _direct_evidence(searchable, start, end, section),
        })
    known = set(known_ids)
    detections: list[dict[str, Any]] = []
    for skill_id, rows in mentions.items():
        term = terms[skill_id]
        found_in = sorted({row["section"] for row in rows})
        rows.sort(key=lambda row: (not row["direct"], row["start_char"]))
        detections.append({
            "skill_id": skill_id,
            "name": term.name,
            "kind": term.kind,
            "category": term.category,
            "sections": found_in,
            "mention_count": len(rows),
            "mentions": [
                {key: value for key, value in row.items() if key != "direct"}
                for row in rows[:MENTIONS_PER_SKILL]
            ],
            "already_known": skill_id in known,
            "suggested": rows[0]["direct"],
            "found_by": sorted(found_by[skill_id]),
        })
    detections.sort(key=lambda row: (not row["suggested"], str(row["name"]).casefold()))
    method = "Matched reviewed names and aliases. Only the skills you confirm are saved"
    if model_spans is not None:
        method += (
            ". A fine-tuned skill model also read your CV: skills it found that the name "
            "matching missed are marked, and names without a reviewed match are listed "
            "separately and never added to your profile"
        )
    return {
        "taxonomy_version": vocabulary.version,
        "text_characters": len(text),
        "sections_found": sorted({section.name for section in sections} - {"other"}),
        "coordination": coordination,
        "detections": detections,
        "untracked": sorted(untracked.values(),
                            key=lambda row: (-row["score"], row["name"].casefold()))[
            :UNTRACKED_SHOWN],
        "method": method,
    }
