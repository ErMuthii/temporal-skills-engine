"""Read-only analytics over public corpora; private email workspaces stay separate."""

import re
from typing import Annotated, Any, Literal
from urllib.parse import urlencode

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from starlette.concurrency import run_in_threadpool

from skillgap.api.auth import UserId, require_user
from skillgap.api.dependencies import DatabaseSession
from skillgap.core.config import settings
from skillgap.database.models import MarketBatch, MarketCorpus, MarketPosting, UserPreference
from skillgap.market.explanations import ExplanationError, explain_skill
from skillgap.market.gap import build_gap
from skillgap.market.gap_pdf import render_gap_pdf
from skillgap.market.learning_task_store import (
    learning_snapshot_ready,
    learning_task_report,
    prepare_learning_task_index,
    reserve_learning_task_build,
)
from skillgap.market.narrative import explain_with_writer
from skillgap.market.nearest import nearest_targets
from skillgap.market.report_transport import (
    completed_reports,
    encode_report,
    report_response,
    save_report,
    saved_report,
    wire_cache_key,
)
from skillgap.market.role_store import role_catalogue
from skillgap.market.statistics import report_cache_key, skill_evidence, trend_report
from skillgap.market.usage_store import skill_usage
from skillgap.market.vocabulary_store import VocabularyUnavailable, batch_vocabulary
from skillgap.preprocessing.documents import UnreadableDocument
from skillgap.services.cv_skills import MAX_CV_BYTES, propose_cv_skills
from skillgap.services.github_skills import (
    MAX_REPOSITORIES,
    MAX_SOURCE_LENGTH,
    GitHubImportError,
    GitHubSkillProposal,
    RepositoryLookup,
    lookup_repositories,
    propose_github_skills,
)
from skillgap.services.practice_ideas import (
    PracticeIdea,
    PracticeIdeaUnavailable,
    make_practice_idea,
    practice_ideas_available,
)

router = APIRouter(
    prefix="/market", tags=["market analytics"], dependencies=[Depends(require_user)]
)
Role = Literal[
    "software_engineering",
    "data_ai",
    "infrastructure",
    "cybersecurity",
    "quality_assurance",
    "mobile_development",
]


def database_error() -> HTTPException:
    return HTTPException(503, "Market database unavailable or not migrated. Run make migrate.")


@router.get("/corpora")
async def corpora(session: DatabaseSession) -> dict[str, Any]:
    try:
        rows = await session.scalars(
            select(MarketCorpus).order_by(MarketCorpus.created_at.desc()).limit(20)
        )
        return {
            "items": [
                {
                    "corpus_id": row.corpus_id,
                    "posting_count": row.posting_count,
                    "created_at": row.created_at.isoformat(),
                    "manifest": row.manifest,
                }
                for row in rows
            ]
        }
    except SQLAlchemyError as error:
        raise database_error() from error


@router.get("/corpora/{corpus_id}/facets")
async def facets(
    corpus_id: str, session: DatabaseSession, role: Role | None = None
) -> dict[str, Any]:
    try:
        corpus = await session.get(MarketCorpus, corpus_id)
        if corpus is None:
            raise HTTPException(404, "Corpus not found")
        conditions = [MarketPosting.corpus_id == corpus_id]
        if role:
            conditions.append(MarketPosting.role_family == role)
        country_counts = await session.execute(
            select(MarketPosting.country, func.count())
            .where(*conditions)
            .group_by(MarketPosting.country)
        )
        role_counts = await session.execute(
            select(MarketPosting.role_family, func.count())
            .where(*conditions)
            .group_by(MarketPosting.role_family)
        )
        countries = [
            {
                "country": country or "Unknown",
                "postings": count,
                "known_geography": country is not None,
                "minimum_total_sample_met": count >= 30,
            }
            for country, count in country_counts
        ]
        return {
            "corpus_id": corpus_id,
            "filters": {"role": role},
            "countries": sorted(countries, key=lambda row: -row["postings"]),
            "roles": [{"role": role, "postings": count} for role, count in role_counts],
            "geography_basis": (
                "Supplier normalization; unknown geography is retained in overall denominators"
            ),
            "comparison_policy": (
                "Each filtered month also needs 30 postings and complete extraction "
                "for a trend comparison"
            ),
        }
    except SQLAlchemyError as error:
        raise database_error() from error


@router.get("/batches")
async def batches(session: DatabaseSession, corpus_id: str | None = None) -> dict[str, Any]:
    try:
        query = select(MarketBatch).order_by(MarketBatch.created_at.desc()).limit(30)
        if corpus_id:
            query = query.where(MarketBatch.corpus_id == corpus_id)
        pinned = settings.market_presentation_batch_id
        if pinned:
            if not await learning_snapshot_ready(session, pinned):
                raise HTTPException(503, "The presentation snapshot is unavailable")
            query = query.where(MarketBatch.batch_id == pinned, MarketBatch.status == "completed")
        rows = await session.scalars(query)
        return {
            "items": [
                {
                    "batch_id": row.batch_id,
                    "corpus_id": row.corpus_id,
                    "status": row.status,
                    "config": row.config,
                    "created_at": row.created_at.isoformat(),
                    "completed_at": row.completed_at.isoformat() if row.completed_at else None,
                }
                for row in rows
            ]
        }
    except SQLAlchemyError as error:
        raise database_error() from error


@router.get("/batches/{batch_id}/trends", response_model=None)
async def trends(
    batch_id: str,
    session: DatabaseSession,
    request: Request,
    role: Role | None = None,
    country: Annotated[str | None, Query(min_length=1, max_length=100)] = None,
    compact: bool = False,
) -> dict[str, Any] | Response:
    try:
        key = wire_cache_key(report_cache_key(batch_id, role, country, 30))
        if compact:
            body = completed_reports.get(key)
            if body is None:
                body = await saved_report(session, key)
                if body is not None:
                    completed_reports.put(key, body)
            if body is not None:
                return report_response(body, request.headers.get("accept-encoding", ""),
                                       completed=True)
        report = await trend_report(session, batch_id, role=role, country=country)
        await session.commit()
        if compact:
            body = await run_in_threadpool(encode_report, report)
            completed = report["batch_status"] == "completed"
            if completed:
                await save_report(session, key, batch_id, body)
                completed_reports.put(key, body)
            return report_response(body, request.headers.get("accept-encoding", ""),
                                   completed=completed)
        return report
    except SQLAlchemyError as error:
        raise database_error() from error
    except ValueError as error:
        raise HTTPException(404, str(error)) from error


@router.get("/batches/{batch_id}/skills/{skill_id}/evidence")
async def evidence(
    batch_id: str,
    skill_id: str,
    session: DatabaseSession,
    period: Annotated[str | None, Query(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")] = None,
    role: Role | None = None,
    country: Annotated[str | None, Query(min_length=1, max_length=100)] = None,
    limit: Annotated[int, Query(ge=1, le=30)] = 10,
) -> dict[str, Any]:
    try:
        return {
            "items": await skill_evidence(
                session, batch_id, skill_id, period=period, role=role, country=country, limit=limit
            )
        }
    except SQLAlchemyError as error:
        raise database_error() from error
    except ValueError as error:
        raise HTTPException(404, str(error)) from error


@router.get("/batches/{batch_id}/skills/{skill_id}/learning-tasks")
async def learning_tasks(
    batch_id: str,
    skill_id: str,
    session: DatabaseSession,
    background: BackgroundTasks,
    role: Role | None = None,
    country: Annotated[str | None, Query(min_length=1, max_length=100)] = None,
    period: Annotated[str | None, Query(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")] = None,
    target_role: Annotated[str | None, Query(min_length=1, max_length=100)] = None,
) -> dict[str, Any]:
    try:
        result = await learning_task_report(
            session, batch_id, skill_id, role=role, country=country, period=period,
            target_role=target_role,
        )
        if result["state"] == "preparing" and reserve_learning_task_build(batch_id, skill_id):
            background.add_task(prepare_learning_task_index, batch_id, skill_id)
        return {**result, "practice_ideas_available": practice_ideas_available()}
    except SQLAlchemyError as error:
        raise database_error() from error
    except ValueError as error:
        raise HTTPException(404, str(error)) from error


class PracticeIdeaInput(BaseModel):
    task_id: str | None = Field(default=None, min_length=1, max_length=120)


@router.post("/batches/{batch_id}/skills/{skill_id}/practice-idea")
async def practice_idea(
    batch_id: str,
    skill_id: str,
    body: PracticeIdeaInput,
    response: Response,
    session: DatabaseSession,
    role: Role | None = None,
    country: Annotated[str | None, Query(min_length=1, max_length=100)] = None,
    period: Annotated[str | None, Query(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")] = None,
    target_role: Annotated[str | None, Query(min_length=1, max_length=100)] = None,
) -> PracticeIdea:
    response.headers["Cache-Control"] = "private, no-store"
    try:
        return await make_practice_idea(
            session, batch_id, skill_id, role=role, country=country, period=period,
            target_role=target_role, task_id=body.task_id,
        )
    except PracticeIdeaUnavailable as error:
        raise HTTPException(error.status, str(error)) from error
    except SQLAlchemyError as error:
        raise database_error() from error
    except ValueError as error:
        raise HTTPException(404, str(error)) from error


@router.get("/batches/{batch_id}/skills/{skill_id}/usage")
async def usage(
    batch_id: str,
    skill_id: str,
    session: DatabaseSession,
    role: Role | None = None,
) -> dict[str, Any]:
    """How postings use the skill: sentence groups, if built for this batch and pathway."""
    try:
        return await skill_usage(session, batch_id, skill_id, role=role)
    except SQLAlchemyError as error:
        raise database_error() from error
    except ValueError as error:
        raise HTTPException(404, str(error)) from error


@router.get("/batches/{batch_id}/skills/{skill_id}/explanation")
async def explanation(
    batch_id: str,
    skill_id: str,
    session: DatabaseSession,
    period: Annotated[str | None, Query(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")] = None,
    role: Role | None = None,
    country: Annotated[str | None, Query(min_length=1, max_length=100)] = None,
    writer: Literal["configured", "template"] = "configured",
) -> dict[str, Any]:
    """Checked template sentences, reworded by the configured writer when the rewrite passes.

    `writer=template` always returns the deterministic wording.
    """
    try:
        report = await trend_report(session, batch_id, role=role, country=country)
        await session.commit()
        template = explain_skill(report, skill_id, period)
        return await explain_with_writer(
            session, report, template,
            "template" if writer == "template" else settings.explanation_writer,
        )
    except SQLAlchemyError as error:
        raise database_error() from error
    except ValueError as error:
        raise HTTPException(404, str(error)) from error
    except ExplanationError as error:
        # Fail closed: an explanation that disagrees with the data is never shown.
        raise HTTPException(500, "The explanation did not match the data and was withheld") \
            from error


@router.get("/batches/{batch_id}/gap")
async def gap(
    batch_id: str,
    session: DatabaseSession,
    user_id: UserId,
    role: Role,
    country: Annotated[str | None, Query(min_length=1, max_length=100)] = None,
    kind: Literal[
        "all", "language", "framework", "tool", "skill", "concept", "methodology",
        "certification",
    ] = "all",
    target_role: Annotated[str | None, Query(min_length=1, max_length=100)] = None,
) -> dict[str, Any]:
    """The signed-in student's marked skills against their target pathway or role, pooled."""
    try:
        preference = await session.get(UserPreference, user_id)
        return await build_gap(
            session, batch_id, role=role, country=country, kind=kind,
            known_ids=preference.known_skill_ids if preference else [],
            target_role=target_role,
        )
    except SQLAlchemyError as error:
        raise database_error() from error
    except ValueError as error:
        raise HTTPException(404, str(error)) from error


@router.get("/batches/{batch_id}/gap.pdf")
async def gap_pdf(
    batch_id: str,
    request: Request,
    session: DatabaseSession,
    user_id: UserId,
    background: BackgroundTasks,
    role: Role,
    country: Annotated[str | None, Query(min_length=1, max_length=100)] = None,
    kind: Literal[
        "all", "language", "framework", "tool", "skill", "concept", "methodology",
        "certification",
    ] = "all",
    target_role: Annotated[str | None, Query(min_length=1, max_length=100)] = None,
) -> Response:
    """The full gap report as an A4 PDF, built from the same data as the page."""
    try:
        preference = await session.get(UserPreference, user_id)
        known = preference.known_skill_ids if preference else []
        report = await build_gap(
            session, batch_id, role=role, country=country, kind=kind, known_ids=known,
            target_role=target_role, include_skill_groups=True,
        )
        nearest_roles = await nearest_targets(session, batch_id, known)
        learning = []
        learning_preparing = False
        filters = report["filters"]
        for skill in report["gaps"][:3]:
            tasks = await learning_task_report(
                session, batch_id, skill["skill_id"], role=filters["role"],
                country=filters["country"], target_role=filters["target_role"],
            )
            if tasks["state"] == "preparing":
                learning_preparing = True
                if reserve_learning_task_build(batch_id, skill["skill_id"]):
                    background.add_task(prepare_learning_task_index, batch_id, skill["skill_id"])
            if tasks["items"]:
                learning.append({
                    **tasks["items"][0],
                    "skill_name": skill["name"],
                    "skill_share_pct": skill["share_pct"],
                    "matching_postings": tasks["matching_postings"],
                })
        report["learning_tasks"] = learning
        report["learning_tasks_preparing"] = learning_preparing
        comparison = urlencode({
            "role": filters["role"], "kind": filters["kind"],
            "country": filters["country"] or "", "target_role": filters["target_role"] or "",
        })
        # A downloadable link should only point to a frontend configured for this instance.
        origins = [value.rstrip("/") for value in settings.clerk_authorized_parties
                   if value.startswith(("http://", "https://"))]
        source = request.headers.get("origin") or request.headers.get("referer", "")
        origin = next((value for value in origins if source == value
                       or source.startswith(f"{value}/")), origins[0] if origins else "")
        document = render_gap_pdf(
            report, nearest_roles, app_url=f"{origin}/gap?{comparison}" if origin else None)
    except SQLAlchemyError as error:
        raise database_error() from error
    except ValueError as error:
        raise HTTPException(404, str(error)) from error
    name = re.sub(r"[^a-z0-9]+", "-", (report["filters"].get("target_role") or role).lower())
    return Response(
        document,
        media_type="application/pdf",
        headers={
            "Content-Disposition":
                f'attachment; filename="skills-gap-{name}-{report["gap_id"]}.pdf"',
            "Cache-Control": "private, no-store",
        },
    )


@router.get("/batches/{batch_id}/roles")
async def roles(batch_id: str, session: DatabaseSession) -> dict[str, Any]:
    """Specific roles under each pathway, with pooled postings and whether they have a profile."""
    try:
        return await role_catalogue(session, batch_id)
    except SQLAlchemyError as error:
        raise database_error() from error
    except ValueError as error:
        raise HTTPException(404, str(error)) from error


@router.get("/batches/{batch_id}/nearest")
async def nearest(batch_id: str, session: DatabaseSession, user_id: UserId) -> dict[str, Any]:
    """Pathways and roles whose postings the signed-in student's skills most resemble."""
    try:
        preference = await session.get(UserPreference, user_id)
        return await nearest_targets(
            session, batch_id, preference.known_skill_ids if preference else [])
    except SQLAlchemyError as error:
        raise database_error() from error
    except ValueError as error:
        raise HTTPException(404, str(error)) from error


class GitHubLookupInput(BaseModel):
    source: str = Field(min_length=1, max_length=MAX_SOURCE_LENGTH)
    page: int = Field(default=1, ge=1)


class GitHubScanInput(BaseModel):
    repositories: list[Annotated[str, Field(min_length=3, max_length=140)]] = Field(
        min_length=1, max_length=MAX_REPOSITORIES,
    )


@router.post("/github-repositories")
async def github_repositories(body: GitHubLookupInput, response: Response) -> RepositoryLookup:
    """Find public repositories the signed-in user can select for a skills import."""
    response.headers["Cache-Control"] = "private, no-store"
    try:
        return await lookup_repositories(body.source, body.page)
    except GitHubImportError as error:
        raise HTTPException(error.status, str(error)) from error


@router.post("/batches/{batch_id}/github-skills")
async def github_skills(
    batch_id: str, body: GitHubScanInput, response: Response, session: DatabaseSession,
) -> GitHubSkillProposal:
    """Suggest skill IDs from public repository metadata for the user to confirm."""
    response.headers["Cache-Control"] = "private, no-store"
    try:
        vocabulary = await batch_vocabulary(session, batch_id)
        await session.rollback()  # Release the connection before making GitHub requests.
        return await propose_github_skills(body.repositories, vocabulary)
    except GitHubImportError as error:
        raise HTTPException(error.status, str(error)) from error
    except VocabularyUnavailable as error:
        raise HTTPException(409, str(error)) from error
    except ValueError as error:
        raise HTTPException(404, str(error)) from error
    except SQLAlchemyError as error:
        raise database_error() from error


@router.post("/batches/{batch_id}/cv-skills")
async def cv_skills(
    batch_id: str, request: Request, response: Response, session: DatabaseSession,
    user_id: UserId,
) -> dict[str, Any]:
    """Skills named in an uploaded CV, for the student to confirm. Nothing is stored.

    The body is the raw file (PDF, Word .docx or UTF-8 text), read into memory with a size
    cap. Multipart parsing is avoided because it spools large uploads to temporary files.
    """
    response.headers["Cache-Control"] = "private, no-store"
    data = bytearray()
    async for chunk in request.stream():
        data.extend(chunk)
        if len(data) > MAX_CV_BYTES:
            raise HTTPException(413, "CVs are limited to 5 MB")
    try:
        return await propose_cv_skills(session, batch_id, user_id, bytes(data))
    except SQLAlchemyError as error:
        raise database_error() from error
    except VocabularyUnavailable as error:
        raise HTTPException(409, str(error)) from error
    except UnreadableDocument as error:
        raise HTTPException(415, str(error)) from error
    except ValueError as error:
        status = 404 if str(error) == "Extraction batch not found" else 422
        raise HTTPException(status, str(error)) from error
