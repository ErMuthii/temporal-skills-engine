"""Skills named in a CV, matched exactly as the market batch matched postings.

Proposals only: nothing here is saved, and the student confirms each skill before it joins
their profile.
"""

from collections import defaultdict
from typing import Any

from skillgap.annotation.suggestions import alias_matches, coordinated_matches, coordination_index
from skillgap.annotation.taxonomy import TechnologyVocabulary
from skillgap.market.statistics import excerpt_bounds
from skillgap.preprocessing.cv import repair_layout, section_at, split_sections

MAX_CV_CHARACTERS = 50_000
MENTIONS_PER_SKILL = 3
# Skills found only here start unticked: an interest is not a skill someone can use today.
UNTICKED_SECTIONS = frozenset({"interests"})


def detect_skills(
    raw_text: str,
    vocabulary: TechnologyVocabulary,
    known_ids: list[str],
    *,
    coordination: bool = False,
) -> dict[str, Any]:
    """`coordination` should follow the batch: CV matching mirrors how its postings were read."""
    text = repair_layout(raw_text)
    if not text.strip():
        raise ValueError("No text was found in this CV")
    if len(text) > MAX_CV_CHARACTERS:
        raise ValueError(f"CV text is limited to {MAX_CV_CHARACTERS:,} characters")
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
    mentions: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for skill_id, start, end in sorted(selected, key=lambda row: row[1]):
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
        })
    detections.sort(key=lambda row: str(row["name"]).casefold())
    return {
        "taxonomy_version": vocabulary.version,
        "text_characters": len(text),
        "sections_found": sorted({section.name for section in sections} - {"other"}),
        "coordination": coordination,
        "detections": detections,
        "method": (
            "Exact names and listed aliases from the batch vocabulary, including a name shared "
            "across a list such as \"unit and integration testing\"; nothing is inferred, "
            "and only the skills you confirm are saved"
            if coordination
            else "Exact names and listed aliases from the batch vocabulary; nothing is inferred, "
            "and only the skills you confirm are saved"
        ),
    }
