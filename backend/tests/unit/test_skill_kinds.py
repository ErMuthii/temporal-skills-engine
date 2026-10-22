"""Every v5 term has a kind, and pre-v5 snapshots keep their serialized form and hashes."""

import json
from pathlib import Path

from skillgap.annotation.taxonomy import SKILL_KINDS, TechnologyTerm, TechnologyVocabulary
from skillgap.market.statistics import assemble_statistics

BASE = Path(__file__).parents[2] / "src/skillgap/annotation/skill_taxonomy.json"


def test_base_vocabulary_classifies_every_term() -> None:
    vocabulary = TechnologyVocabulary.model_validate_json(BASE.read_text(encoding="utf-8"))
    assert vocabulary.version == "local-skills/v5"
    assert all(term.kind in SKILL_KINDS for term in vocabulary.terms)
    assert {term.kind for term in vocabulary.terms} == set(SKILL_KINDS)


def test_unclassified_terms_serialize_exactly_as_before_kinds_existed() -> None:
    legacy = {"id": "skill:git", "name": "Git", "category": "Delivery", "aliases": []}
    term = TechnologyTerm.model_validate_json(json.dumps(legacy))
    assert term.kind is None
    assert term.model_dump(mode="json") == legacy
    assert json.loads(term.model_dump_json()) == legacy


def test_trend_rows_carry_kind_without_changing_denominators() -> None:
    from collections import Counter

    stats = assemble_statistics(
        ["2026-01"], Counter({"2026-01": 10}), Counter({"2026-01": 10}),
        {"skill:git": Counter({"2026-01": 4}), "skill:ccna": Counter({"2026-01": 1})},
        Counter({("skill:git", "2026-01"): 4, ("skill:ccna", "2026-01"): 1}), 0,
        {"skill:git": "Git", "skill:ccna": "CCNA"}, Counter({"2026-01": 5}),
        kinds={"skill:git": "tool"},
    )
    rows = {row["skill_id"]: row for row in stats["skills"]}
    assert rows["skill:git"]["kind"] == "tool"
    assert rows["skill:ccna"]["kind"] is None
    assert rows["skill:ccna"]["periods"][0]["total_postings"] == 10
