"""Coordination expansion reads a shared head across a list, never a new skill."""

import pytest

from skillgap.annotation.suggestions import (
    coordinated_matches,
    coordination_index,
    propose_spans,
)
from skillgap.annotation.taxonomy import TechnologyVocabulary
from skillgap.extraction.cv import detect_skills
from skillgap.extraction.engine import extract

VOCABULARY = TechnologyVocabulary.model_validate({
    "version": "synthetic/coordination",
    "terms": [
        {"id": "skill:relational", "name": "Relational databases", "category": "Databases",
         "kind": "concept", "aliases": ["Relational database"]},
        {"id": "skill:nosql", "name": "NoSQL databases", "category": "Databases",
         "kind": "concept", "aliases": ["NoSQL", "Document databases"]},
        {"id": "skill:databases", "name": "Databases", "category": "Databases",
         "kind": "concept", "aliases": []},
        {"id": "skill:unit", "name": "Unit testing", "category": "Testing", "kind": "skill",
         "aliases": ["Unit tests"]},
        {"id": "skill:tdd", "name": "Test-driven development", "category": "Testing",
         "kind": "methodology", "aliases": []},
        {"id": "skill:frontend", "name": "Front-end development", "category": "Web",
         "kind": "skill", "aliases": []},
        {"id": "skill:python", "name": "Python", "category": "Languages", "kind": "language",
         "aliases": []},
        {"id": "skill:java", "name": "Java", "category": "Languages", "kind": "language",
         "aliases": []},
        {"id": "skill:aws-lambda", "name": "AWS Lambda", "category": "Cloud", "kind": "tool",
         "aliases": [], "match_case": True},
        {"id": "skill:c-programming", "name": "C programming", "category": "Languages",
         "kind": "language", "aliases": []},
    ],
})
INDEX = coordination_index(VOCABULARY.terms)


def _found(text: str) -> list[tuple[str, str]]:
    return [(text[start:end], term.id) for term, start, end in coordinated_matches(text, INDEX)]


@pytest.mark.parametrize(("text", "expected"), [
    ("Experience with relational or document databases.", [("relational", "skill:relational")]),
    ("relational and/or NoSQL databases", [("relational", "skill:relational")]),
    ("Knowledge of relational/document databases", [("relational", "skill:relational")]),
    ("Strong unit and integration testing skills", [("unit", "skill:unit")]),
    ("Unit, smoke and integration tests", [("Unit", "skill:unit")]),
    ("Unit, integration, and end-to-end tests", [("Unit", "skill:unit")]),
    ("Familiar with test- and behaviour-driven development", [("test", "skill:tdd")]),
    ("front- and back-end development", [("front", "skill:frontend")]),
])
def test_elided_conjuncts_are_completed_by_the_shared_head(text, expected):
    assert _found(text) == expected


@pytest.mark.parametrize("text", [
    "We need Python and Java developers",
    "relational. Document databases",
    "relational\n- document databases",
    "Experience with relational databases",
    "relational, document databases",
    "aws and gcp Lambda functions",
    "Grade c and Java programming",
])
def test_no_span_without_a_coordinated_list_that_completes_an_alias(text):
    assert _found(text) == []


def test_case_exact_terms_need_the_listed_spelling():
    assert _found("C and Java programming") == [("C", "skill:c-programming")]
    assert _found("AWS and Azure Lambda") == [("AWS", "skill:aws-lambda")]


def test_spans_follow_the_evidence_invariants_on_the_configured_vocabulary():
    text = (
        "We use relational or document databases, unit and integration tests, and "
        "test- and behaviour-driven development. SQL and NoSQL databases; Python and Java."
    )
    spans, counts = propose_spans(text, lambda _: [], threshold=0.4)
    previous_end = 0
    for row in spans:
        assert text[row.start_char:row.end_char] == row.surface
        assert row.start_char >= previous_end
        previous_end = row.end_char
    assert len({(row.start_char, row.end_char) for row in spans}) == len(spans)
    assert counts["coordination_candidates"] >= 1
    assert any(row.origin == "coordination_match" for row in spans)


def test_switching_coordination_off_restores_the_contiguous_baseline():
    text = "relational or document databases and unit and integration tests"
    with_coordination = extract(text, "dictionary")
    without = extract(text, "dictionary", coordination=False)
    assert all(row.origin != "coordination_match" for row in without.mentions)
    added = {(row.start_char, row.end_char) for row in with_coordination.mentions} - {
        (row.start_char, row.end_char) for row in without.mentions
    }
    assert {text[start:end] for start, end in added} == {"relational", "unit"}


def test_cv_detection_applies_coordination_only_when_the_batch_did():
    cv = "Skills\nUnit and integration testing, relational or document databases\n"
    plain = detect_skills(cv, VOCABULARY, [])
    expanded = detect_skills(cv, VOCABULARY, [], coordination=True)
    plain_ids = {row["skill_id"] for row in plain["detections"]}
    expanded_ids = {row["skill_id"] for row in expanded["detections"]}
    assert "skill:unit" not in plain_ids and "skill:relational" not in plain_ids
    assert {"skill:unit", "skill:relational", "skill:nosql"} <= expanded_ids
    assert expanded["coordination"] is True and plain["coordination"] is False
