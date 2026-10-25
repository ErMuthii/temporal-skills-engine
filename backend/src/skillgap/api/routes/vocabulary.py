"""Administrator-only vocabulary review: O*NET candidates and audits of automated cycles.

Decisions remain separate from promotion.
"""

import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from skillgap.annotation.taxonomy import TECHNOLOGY_TERMS, SkillKind
from skillgap.api.auth import require_admin
from skillgap.api.dependencies import DatabaseSession
from skillgap.core.config import settings
from skillgap.database.models import MarketCandidateDecision
from skillgap.market.candidate_llm import load_suggestions
from skillgap.market.candidate_review import (
    DecisionInput,
    build_name_only_bulk_plan,
    candidate_hash,
    load_discovery,
    validate_decision,
)
from skillgap.market.vocabulary_cycle import (
    audit_decision,
    audit_queue,
    cycle_decisions,
    cycle_summaries,
)

router = APIRouter(prefix="/vocabulary", tags=["vocabulary review"])
AdminId = Annotated[str, Depends(require_admin)]


class BulkDecisionInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    preview_id: str = Field(pattern=r"^[a-f0-9]{64}$")
    min_postings: int = Field(ge=1)
    limit: int = Field(ge=1, le=200)
    confirm: Literal[True]


class AuditInput(BaseModel):
    """Confirm the automatic decision, or replace it with a reviewed one."""

    model_config = ConfigDict(extra="forbid", strict=True)

    verdict: Literal["confirm", "change"]
    decision: DecisionInput | None = None
    kind: SkillKind | None = None
    category: str | None = Field(default=None, min_length=2, max_length=100)


def _discovery() -> tuple[str, dict[str, Any], list[dict[str, Any]]]:
    try:
        return load_discovery(
            settings.annotation_data_root / "processed/candidate_discovery",
            settings.candidate_discovery_id or None,
        )
    except (OSError, ValueError) as error:
        raise HTTPException(503, str(error)) from error


async def _latest_decisions(
    session: DatabaseSession, discovery_id: str
) -> dict[str, MarketCandidateDecision]:
    rows = await session.scalars(
        select(MarketCandidateDecision)
        .where(MarketCandidateDecision.discovery_id == discovery_id)
        .order_by(MarketCandidateDecision.decision_id)
    )
    return {row.candidate_id: row for row in rows}


def _suggestions(discovery_id: str, ranked: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    try:
        return load_suggestions(
            settings.annotation_data_root / "processed/candidate_triage", discovery_id, ranked
        )
    except (OSError, ValueError) as error:
        raise HTTPException(503, "Groq suggestions are unavailable or invalid") from error


def _reserved_names(decisions: dict[str, MarketCandidateDecision]) -> set[str]:
    return {row.approved_name for row in decisions.values()
            if row.decision == "approve_new" and row.approved_name is not None}


def _display(
    row: dict[str, Any], decision: MarketCandidateDecision | None,
    suggestion: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        **row,
        "candidate_sha256": candidate_hash(row),
        "suggestion": suggestion,
        "review": None if decision is None else {
            "decision": decision.decision,
            "target_skill_id": decision.target_skill_id,
            "approved_name": decision.approved_name,
            "note": decision.note,
            "reviewer_user_id": decision.reviewer_user_id,
            "reviewed_at": decision.reviewed_at.isoformat(),
        },
    }


@router.get("/candidates")
async def candidates(
    _admin: AdminId,
    session: DatabaseSession,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    status: Literal["pending", "reviewed", "all"] = "pending",
    min_postings: Annotated[int, Query(ge=0)] = 1,
    query: Annotated[str | None, Query(max_length=100)] = None,
) -> dict[str, Any]:
    discovery_id, manifest, ranked = _discovery()
    try:
        decisions = await _latest_decisions(session, discovery_id)
    except SQLAlchemyError as error:
        raise HTTPException(
            503, "Vocabulary decision database unavailable. Run make migrate."
        ) from error
    suggestions = _suggestions(discovery_id, ranked)
    matching = [
        row for row in ranked
        if row["unique_postings"] >= min_postings
        and (not query or query.casefold() in str(row["example"]).casefold())
        and (status == "all" or (row["candidate_id"] in decisions) == (status == "reviewed"))
    ]
    return {
        "discovery_id": discovery_id,
        "scanned_postings": manifest["scanned_postings"],
        "excluded_test_postings": manifest["excluded_test_postings"],
        "total": len(matching),
        "offset": offset,
        "items": [
            _display(row, decisions.get(row["candidate_id"]), suggestions.get(row["candidate_id"]))
            for row in matching[offset:offset + limit]
        ],
        "active_skill_targets": [
            {"id": term.id, "name": term.name} for term in TECHNOLOGY_TERMS
        ],
    }


@router.get("/bulk-preview")
async def bulk_preview(
    _admin: AdminId,
    session: DatabaseSession,
    min_postings: Annotated[int, Query(ge=1)] = 100,
    limit: Annotated[int, Query(ge=1, le=200)] = 200,
) -> dict[str, Any]:
    discovery_id, _, ranked = _discovery()
    try:
        decisions = await _latest_decisions(session, discovery_id)
    except SQLAlchemyError as error:
        raise HTTPException(503, "Vocabulary decision database unavailable") from error
    return build_name_only_bulk_plan(
        discovery_id, ranked, _suggestions(discovery_id, ranked), set(decisions),
        min_postings=min_postings, limit=limit, reserved_names=_reserved_names(decisions),
    )


@router.post("/bulk-decisions")
async def bulk_decisions(
    payload: BulkDecisionInput, admin_id: AdminId, session: DatabaseSession
) -> dict[str, Any]:
    discovery_id, _, ranked = _discovery()
    try:
        decisions = await _latest_decisions(session, discovery_id)
    except SQLAlchemyError as error:
        raise HTTPException(503, "Vocabulary decision database unavailable") from error
    preview = build_name_only_bulk_plan(
        discovery_id, ranked, _suggestions(discovery_id, ranked), set(decisions),
        min_postings=payload.min_postings, limit=payload.limit,
        reserved_names=_reserved_names(decisions),
    )
    if preview["preview_id"] != payload.preview_id or preview["total"] == 0:
        raise HTTPException(409, "Bulk preview changed or is empty; preview again")
    reviewed_at = datetime.now(UTC)
    try:
        for row in preview["items"]:
            decision = DecisionInput.model_validate(row["payload"])
            session.add(MarketCandidateDecision(
                discovery_id=discovery_id, candidate_id=row["candidate_id"],
                candidate_sha256=decision.candidate_sha256, decision=decision.decision,
                target_skill_id=decision.target_skill_id, approved_name=decision.approved_name,
                note=decision.note, reviewer_user_id=admin_id, reviewed_at=reviewed_at,
            ))
        await session.commit()
    except SQLAlchemyError as error:
        await session.rollback()
        raise HTTPException(503, "Could not save bulk vocabulary decisions") from error
    return {"preview_id": preview["preview_id"], "saved": preview["total"],
            "approve_new": preview["approve_new"], "merge_alias": preview["merge_alias"],
            "reject": preview["reject"]}


@router.post("/candidates/{candidate_id}/decisions")
async def decide(
    candidate_id: str, payload: DecisionInput, admin_id: AdminId, session: DatabaseSession
) -> dict[str, Any]:
    discovery_id, _, ranked = _discovery()
    candidate = next((row for row in ranked if row["candidate_id"] == candidate_id), None)
    if candidate is None:
        raise HTTPException(404, "Candidate not found in this discovery run")
    try:
        approved_name = validate_decision(candidate, payload)
    except ValueError as error:
        raise HTTPException(409, str(error)) from error
    record = MarketCandidateDecision(
        discovery_id=discovery_id,
        candidate_id=candidate_id,
        candidate_sha256=payload.candidate_sha256,
        decision=payload.decision,
        target_skill_id=payload.target_skill_id,
        approved_name=approved_name,
        note=payload.note.strip(),
        reviewer_user_id=admin_id,
        reviewed_at=datetime.now(UTC),
    )
    try:
        session.add(record)
        await session.commit()
        await session.refresh(record)
    except SQLAlchemyError as error:
        await session.rollback()
        raise HTTPException(503, "Could not save vocabulary decision") from error
    return _display(candidate, record)


def _cycle_folder(cycle_id: str) -> Path:
    if not re.fullmatch(r"[a-f0-9]{24}", cycle_id):
        raise HTTPException(404, "Vocabulary cycle not found")
    folder = settings.annotation_data_root / "processed/vocabulary_cycles" / cycle_id
    if not (folder / "audit" / "sample.json").exists():
        raise HTTPException(404, "This cycle has no audit sample yet")
    return folder


@router.get("/cycles")
async def cycles(_admin: AdminId) -> dict[str, Any]:
    try:
        rows = cycle_summaries(settings.annotation_data_root / "processed/vocabulary_cycles")
    except (OSError, ValueError, KeyError) as error:
        raise HTTPException(503, "Vocabulary cycle records are unreadable") from error
    return {"items": rows}


@router.get("/cycles/{cycle_id}/audit")
async def cycle_audit(cycle_id: str, _admin: AdminId, session: DatabaseSession) -> dict[str, Any]:
    folder = _cycle_folder(cycle_id)
    try:
        decisions = await cycle_decisions(session, folder)
        return audit_queue(folder, decisions)
    except SQLAlchemyError as error:
        raise HTTPException(503, "Vocabulary decision database unavailable") from error
    except (OSError, ValueError, KeyError) as error:
        raise HTTPException(503, "Vocabulary cycle records are unreadable") from error


@router.post("/cycles/{cycle_id}/audit/{candidate_id}")
async def cycle_audit_decide(
    cycle_id: str, candidate_id: str, payload: AuditInput, admin_id: AdminId,
    session: DatabaseSession,
) -> dict[str, Any]:
    folder = _cycle_folder(cycle_id)
    if (payload.verdict == "change") != (payload.decision is not None):
        raise HTTPException(422, "A change needs a decision; a confirmation takes none")
    try:
        decisions = await cycle_decisions(session, folder)
        record = audit_decision(folder, candidate_id, payload.decision, decisions, admin_id,
                                kind=payload.kind, category=payload.category)
        session.add(record)
        await session.commit()
    except LookupError as error:
        raise HTTPException(404, str(error)) from error
    except ValueError as error:
        raise HTTPException(409, str(error)) from error
    except SQLAlchemyError as error:
        await session.rollback()
        raise HTTPException(503, "Could not save the audit decision") from error
    return {"candidate_id": candidate_id, "decision": record.decision,
            "target_skill_id": record.target_skill_id, "approved_name": record.approved_name,
            "note": record.note}
