"""A promoted taxonomy is versioned and rejects conflicting review decisions."""

from datetime import UTC, datetime

import pytest

from skillgap.annotation.taxonomy import TECHNOLOGY_TERMS, TechnologyVocabulary
from skillgap.database.models import MarketCandidateDecision
from skillgap.market.candidate_promotion import build_vocabulary
from skillgap.market.candidate_review import candidate_hash


def _decision(candidate: dict, kind: str, *, target: str | None = None, name: str | None = None):
    return MarketCandidateDecision(
        decision_id=1, discovery_id="full-run", candidate_id=candidate["candidate_id"],
        candidate_sha256=candidate_hash(candidate), decision=kind, target_skill_id=target,
        approved_name=name, note="Reviewed synthetic context", reviewer_user_id="test-admin",
        reviewed_at=datetime(2026, 1, 1, tzinfo=UTC),
    )


def test_promotion_adds_reviewed_new_term_without_mutating_base() -> None:
    base = TechnologyVocabulary(version="local-skills/v3", terms=[TECHNOLOGY_TERMS[0]])
    candidate = {"candidate_id": "onet31:synthetic", "example": "Gradle"}
    vocabulary, manifest = build_vocabulary(
        base, [candidate], [_decision(candidate, "approve_new")], "full-run"
    )
    assert len(base.terms) == 1
    assert len(vocabulary.terms) == 2
    assert vocabulary.version.startswith("local-skills/v4-onet31-")
    assert next(term for term in vocabulary.terms if term.name == "Gradle").category == (
        "O*NET reviewed software"
    )
    assert manifest["counts"]["approved_new"] == 1


def test_promotion_marks_bulk_model_names_as_provisional() -> None:
    base = TechnologyVocabulary(version="local-skills/v3", terms=[TECHNOLOGY_TERMS[0]])
    candidate = {"candidate_id": "onet31:synthetic", "example": "Prometheus"}
    decision = _decision(candidate, "approve_new")
    decision.note = "Groq name-only technical_skill proposal; admin bulk-confirmed."
    vocabulary, _ = build_vocabulary(base, [candidate], [decision], "full-run")
    term = next(term for term in vocabulary.terms if term.name == "Prometheus")
    assert term.category == "O*NET model-assisted provisional"


def test_promotion_detects_conflicting_alias_and_stale_evidence() -> None:
    base = TechnologyVocabulary(version="local-skills/v3", terms=[TECHNOLOGY_TERMS[0]])
    candidate = {"candidate_id": "onet31:synthetic", "example": TECHNOLOGY_TERMS[0].name}
    with pytest.raises(ValueError, match="Conflicting alias"):
        build_vocabulary(
            base, [candidate], [_decision(candidate, "merge_alias", target=TECHNOLOGY_TERMS[0].id)],
            "full-run",
        )
    stale = _decision(candidate, "approve_new")
    stale.candidate_sha256 = "0" * 64
    with pytest.raises(ValueError, match="changed"):
        build_vocabulary(base, [candidate], [stale], "full-run")
