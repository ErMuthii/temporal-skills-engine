"""Read-only analytics over public corpora; private email workspaces stay separate."""

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError

from skillgap.api.auth import require_user
from skillgap.api.dependencies import DatabaseSession
from skillgap.database.models import MarketBatch, MarketCorpus, MarketPosting
from skillgap.market.explanations import ExplanationError, explain_skill
from skillgap.market.statistics import skill_evidence, trend_report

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


@router.get("/batches/{batch_id}/trends")
async def trends(
    batch_id: str,
    session: DatabaseSession,
    role: Role | None = None,
    country: Annotated[str | None, Query(min_length=1, max_length=100)] = None,
) -> dict[str, Any]:
    try:
        report = await trend_report(session, batch_id, role=role, country=country)
        await session.commit()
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


@router.get("/batches/{batch_id}/skills/{skill_id}/explanation")
async def explanation(
    batch_id: str,
    skill_id: str,
    session: DatabaseSession,
    period: Annotated[str | None, Query(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")] = None,
    role: Role | None = None,
    country: Annotated[str | None, Query(min_length=1, max_length=100)] = None,
) -> dict[str, Any]:
    """Template sentences whose every number was re-checked against the trend report."""
    try:
        report = await trend_report(session, batch_id, role=role, country=country)
        await session.commit()
        return explain_skill(report, skill_id, period)
    except SQLAlchemyError as error:
        raise database_error() from error
    except ValueError as error:
        raise HTTPException(404, str(error)) from error
    except ExplanationError as error:
        # Fail closed: an explanation that disagrees with the data is never shown.
        raise HTTPException(500, "The explanation did not match the data and was withheld") \
            from error
