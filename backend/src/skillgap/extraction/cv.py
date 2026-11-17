"""Skills named in a CV, matched exactly as the market batch matched postings.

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
from skillgap.preprocessing.cv import repair_layout, section_at, split_sections

MAX_CV_CHARACTERS = 50_000
MENTIONS_PER_SKILL = 3
# Skills found only here start unticked: an interest is not a skill someone can use today.
UNTICKED_SECTIONS = frozenset({"interests"})
UNTRACKED_SHOWN = 12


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
    terms = {term.id: term for term in vocabulary.terms}
    # Longest match wins and overlaps are dropped, as in market dictionary extraction,
    # so "AWS Lambda" is not also counted as "AWS".
    matches = [
        (term.id, match.start(), match.end())
        for term, match in alias_matches(text, terms.values())
    ]
    if coordination:
        # "unit and integration testing": the elided conjunct, as in batch extraction.
        contiguous = {(start, end) for _, start, end in matches}
        matches += [
            (term.id, start, end)
            for term, start, end in coordinated_matches(text, coordination_index(terms.values()))
            if (start, end) not in contiguous
        ]
    selected: list[tuple[str, int, int]] = []
    for skill_id, start, end in sorted(matches, key=lambda row: (row[1] - row[2], row[1])):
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
        overlapping = [row for row in selected + model_added if start < row[2] and row[1] < end]
        if overlapping:
            for skill_id, _, _ in overlapping:
                found_by[skill_id].add("model")
            continue
        surface = clean_surface(text[start:end])
        if surface is None:
            continue
        matched = _match_term(surface, index, terms)
        if matched is not None:
            model_added.append((matched, start, end))
            found_by[matched].add("model")
        elif distinctive(surface):
            key = group_key(surface)
            if key not in untracked or span["score"] > untracked[key]["score"]:
                excerpt_start, excerpt_end = excerpt_bounds(text, start, end, radius=60)
                untracked[key] = {
                    "name": surface, "section": section_at(sections, start),
                    "score": span["score"],
                    "excerpt": " ".join(text[excerpt_start:excerpt_end].split()),
                }
    mentions: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for skill_id, start, end in sorted(selected + model_added, key=lambda row: row[1]):
        excerpt_start, excerpt_end = excerpt_bounds(text, start, end, radius=60)
        mentions[skill_id].append({
            "surface": text[start:end],
            "section": section_at(sections, start),
            "start_char": start,
            "end_char": end,
            "excerpt": " ".join(text[excerpt_start:excerpt_end].split()),
        })
    known = set(known_ids)
    detections: list[dict[str, Any]] = []
    for skill_id, rows in mentions.items():
        term = terms[skill_id]
        found_in = sorted({row["section"] for row in rows})
        detections.append({
            "skill_id": skill_id,
            "name": term.name,
            "kind": term.kind,
            "category": term.category,
            "sections": found_in,
            "mention_count": len(rows),
            "mentions": rows[:MENTIONS_PER_SKILL],
            "already_known": skill_id in known,
            "suggested": not set(found_in) <= UNTICKED_SECTIONS,
            "found_by": sorted(found_by[skill_id]),
        })
    detections.sort(key=lambda row: str(row["name"]).casefold())
    method = (
        "Exact names and listed aliases from the batch vocabulary, including a name shared "
        "across a list such as \"unit and integration testing\"; nothing is inferred, "
        "and only the skills you confirm are saved"
        if coordination
        else "Exact names and listed aliases from the batch vocabulary; nothing is inferred, "
        "and only the skills you confirm are saved"
    )
    if model_spans is not None:
        method += (
            ". A fine-tuned skill model also read your CV: skills it found that the name "
            "matching missed are marked, and names it found that we do not track yet are listed "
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
