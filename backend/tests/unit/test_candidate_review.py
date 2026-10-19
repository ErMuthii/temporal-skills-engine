"""Candidate decisions are explicit, auditable, and never silently promoted."""

import hashlib
import json

import pytest

from skillgap.annotation.taxonomy import TECHNOLOGY_TERMS
from skillgap.market.candidate_review import (
    DecisionInput,
    build_name_only_bulk_plan,
    candidate_hash,
    load_discovery,
    validate_decision,
)


def test_review_decisions_require_current_evidence_and_valid_target() -> None:
    candidate = {"candidate_id": "onet31:synthetic", "example": "Gradle"}
    digest = candidate_hash(candidate)
    accepted = DecisionInput(
        candidate_sha256=digest, decision="approve_new", note="Build automation tool"
    )
    assert validate_decision(candidate, accepted) == "Gradle"
    merged = DecisionInput(
        candidate_sha256=digest, decision="merge_alias",
        target_skill_id=TECHNOLOGY_TERMS[0].id,
        note="Synthetic alias test",
    )
    assert validate_decision(candidate, merged) is None
    with pytest.raises(ValueError, match="Merge target"):
        validate_decision(candidate, merged.model_copy(update={"target_skill_id": "missing"}))
    with pytest.raises(ValueError, match="changed"):
        validate_decision(candidate, accepted.model_copy(update={"candidate_sha256": "0" * 64}))
    with pytest.raises(ValueError, match="already tracked"):
        validate_decision(
            {"example": "Python"},
            DecisionInput(
                candidate_sha256=candidate_hash({"example": "Python"}),
                decision="approve_new", note="Already in active taxonomy",
            ),
        )


def test_discovery_rejects_modified_ranked_file(tmp_path) -> None:
    folder = tmp_path / "full-run"
    folder.mkdir()
    rows = '{"candidate_id":"onet31:synthetic","example":"Gradle"}\n'
    (folder / "ranked.jsonl").write_text(rows, encoding="utf-8")
    manifest = {
        "identity": {"limit": None},
        "ranked_sha256": hashlib.sha256(rows.encode()).hexdigest(),
    }
    (folder / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    run_id, _, candidates = load_discovery(tmp_path)
    assert run_id == "full-run"
    assert candidates[0]["example"] == "Gradle"
    (folder / "ranked.jsonl").write_text(rows + rows, encoding="utf-8")
    with pytest.raises(ValueError, match="checksum"):
        load_discovery(tmp_path)


def test_name_only_bulk_plan_requires_high_confidence_and_skips_reviewed() -> None:
    ranked = [
        {"candidate_id": "new", "example": "Prometheus", "unique_postings": 200},
        {"candidate_id": "generic", "example": "Route", "unique_postings": 150},
        {"candidate_id": "uncertain", "example": "Scheme", "unique_postings": 130},
        {"candidate_id": "tracked", "example": "Python", "unique_postings": 120},
        {"candidate_id": "reviewed", "example": "Gradle", "unique_postings": 110},
        {"candidate_id": "short", "example": "X", "unique_postings": 105},
        {"candidate_id": "alias", "example": "Jenkins CI", "unique_postings": 102},
        {"candidate_id": "office", "example": "WordPro", "unique_postings": 101,
         "elements": [{"name": "Word processing software"}]},
        {"candidate_id": "design", "example": "Figma", "unique_postings": 101},
    ]
    suggestions = {
        row["candidate_id"]: {
            "version": "onet-candidate-triage/v3-name-only",
            "decision": "reject" if row["candidate_id"] == "generic" else "approve_new",
            "label": "not_technical" if row["candidate_id"] == "generic"
            else "technical_skill",
            "confidence": "high",
            "reason": "Synthetic name-only classification.", "plan_id": "plan",
        } for row in ranked
    }
    plan = build_name_only_bulk_plan(
        "discovery", ranked, suggestions, {"reviewed"}, min_postings=100, limit=200
    )
    assert plan["total"] == 3
    assert plan["approve_new"] == 1
    assert plan["merge_alias"] == 1
    assert plan["reject"] == 1
    assert [row["candidate_id"] for row in plan["items"]] == ["new", "generic", "alias"]
    assert plan["items"][-1]["payload"]["target_skill_id"] == "skill:jenkins"
    assert "without job-context verification" in plan["items"][0]["payload"]["note"]


def test_name_only_bulk_plan_skips_names_approved_in_earlier_batches() -> None:
    ranked = [
        {"candidate_id": "repeat", "example": "Gradle", "unique_postings": 120},
        {"candidate_id": "next", "example": "Prometheus", "unique_postings": 110},
    ]
    suggestions = {
        row["candidate_id"]: {
            "version": "onet-candidate-triage/v3-name-only",
            "decision": "approve_new", "label": "technical_skill", "confidence": "high",
            "reason": "Named technical tool.", "plan_id": "plan",
        } for row in ranked
    }
    plan = build_name_only_bulk_plan(
        "discovery", ranked, suggestions, set(), min_postings=100, limit=200,
        reserved_names={"  GRADLE "},
    )
    assert [row["candidate_id"] for row in plan["items"]] == ["next"]
