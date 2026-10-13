"""Posting-level prevalence, explicit denominators, and adjacent-month comparisons."""

from collections import Counter, defaultdict
from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from skillgap.database.models import (
    MarketBatch,
    MarketCorpus,
    MarketExtraction,
    MarketPosting,
    MarketSkillEvidence,
    Skill,
)


def months(start: date, end: date) -> list[str]:
    periods = []
    current = start.replace(day=1)
    while current < end:
        periods.append(current.strftime("%Y-%m"))
        current = date(
            current.year + (current.month == 12), 1 if current.month == 12 else current.month + 1, 1
        )
    return periods


def build_statistics(
    periods: list[str],
    postings: dict[str, str],
    completed: set[str],
    evidence: list[tuple[str, str | None]],
    names: dict[str, str],
    *,
    minimum_sample: int = 30,
) -> dict[str, Any]:
    totals = Counter(postings.values())
    processed = Counter(period for key, period in postings.items() if key in completed)
    per_skill: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    occurrences: Counter[tuple[str, str]] = Counter()
    unmapped = 0
    for key, skill_id in evidence:
        period = postings.get(key)
        if period is None or key not in completed:
            continue
        if skill_id is None:
            unmapped += 1
            continue
        per_skill[skill_id][period].add(key)
        occurrences[(skill_id, period)] += 1
    period_rows = [
        {
            "period": period,
            "total_postings": totals[period],
            "processed_postings": processed[period],
            "coverage_pct": round(100 * processed[period] / totals[period], 2)
            if totals[period]
            else None,
            "state": "no_data"
            if not totals[period]
            else ("complete" if processed[period] == totals[period] else "partial"),
            "sample_sufficient": totals[period] >= minimum_sample,
        }
        for period in periods
    ]
    skills: list[dict[str, Any]] = []
    for skill_id in sorted(per_skill):
        values: list[dict[str, Any]] = []
        for index, period in enumerate(periods):
            count = len(per_skill[skill_id].get(period, set()))
            complete = totals[period] > 0 and processed[period] == totals[period]
            share = 100 * count / totals[period] if complete else None
            previous = values[index - 1] if index else None
            comparable = bool(
                previous
                and share is not None
                and previous["share_pct"] is not None
                and totals[period] >= minimum_sample
                and previous["total_postings"] >= minimum_sample
            )
            delta = share - previous["share_pct"] if comparable and previous else None
            values.append(
                {
                    "period": period,
                    "postings_mentioning_skill": count,
                    "mention_occurrences": occurrences[(skill_id, period)],
                    "total_postings": totals[period],
                    "share_pct": round(share, 4) if share is not None else None,
                    "change_percentage_points": round(delta, 4) if delta is not None else None,
                    "relative_change_pct": round(100 * delta / previous["share_pct"], 4)
                    if delta is not None and comparable and previous and previous["share_pct"] > 0
                    else None,
                    "comparison_state": "comparable"
                    if comparable
                    else "insufficient_or_incomplete_data",
                }
            )
        skills.append(
            {
                "skill_id": skill_id,
                "name": names.get(skill_id, skill_id),
                "unique_postings": len(set().union(*per_skill[skill_id].values())),
                "periods": values,
            }
        )
    skills.sort(key=lambda item: (-item["unique_postings"], item["skill_id"]))
    return {
        "total_postings": len(postings),
        "processed_postings": len(set(postings) & completed),
        "periods": period_rows,
        "skills": skills,
        "unmapped_mention_occurrences": unmapped,
        "minimum_comparison_sample": minimum_sample,
        "percentage_definition": (
            "100 × distinct eligible posts mentioning the skill / "
            "all eligible posts in the same period and filters"
        ),
        "counting_unit": "unique hiring post; repeated mentions count once in prevalence",
        "partial_policy": (
            "Percentages are withheld until all posts in that filtered period "
            "have completed extraction"
        ),
    }


async def trend_report(
    session: AsyncSession,
    batch_id: str,
    *,
    role: str | None = None,
    country: str | None = None,
    minimum_sample: int = 30,
) -> dict[str, Any]:
    batch = await session.get(MarketBatch, batch_id)
    if batch is None:
        raise ValueError("Extraction batch not found")
    corpus = await session.get(MarketCorpus, batch.corpus_id)
    if corpus is None:
        raise ValueError("Corpus not found")
    query = select(MarketPosting.posting_key, MarketPosting.period).where(
        MarketPosting.corpus_id == corpus.corpus_id
    )
    if role:
        query = query.where(MarketPosting.role_family == role)
    if country:
        query = query.where(
            MarketPosting.country.is_(None)
            if country == "Unknown"
            else MarketPosting.country == country
        )
    postings = {key: period.strftime("%Y-%m") for key, period in await session.execute(query)}
    completed = set(
        await session.scalars(
            select(MarketExtraction.posting_key).where(MarketExtraction.batch_id == batch_id)
        )
    )
    evidence = [
        (key, skill_id)
        for key, skill_id in await session.execute(
            select(MarketSkillEvidence.posting_key, MarketSkillEvidence.skill_id).where(
                MarketSkillEvidence.batch_id == batch_id
            )
        )
    ]
    names = {
        row.skill_id: row.name
        for row in await session.scalars(
            select(Skill).where(Skill.taxonomy_version == batch.config["taxonomy_version"])
        )
    }
    parameters = corpus.manifest["parameters"]
    periods = months(
        date.fromisoformat(parameters["start"]), date.fromisoformat(parameters["end_exclusive"])
    )
    return {
        "corpus_id": corpus.corpus_id,
        "batch_id": batch_id,
        "batch_status": batch.status,
        "extraction_config": batch.config,
        "source_url": corpus.manifest["source_url"],
        "source_version": corpus.manifest["source_version"],
        "filters": {"role": role, "country": country},
        "data_start": parameters["start"],
        "data_end_exclusive": parameters["end_exclusive"],
        "limitations": corpus.manifest["limitations"],
        **build_statistics(
            periods, postings, completed, evidence, names, minimum_sample=minimum_sample
        ),
    }


async def skill_evidence(
    session: AsyncSession,
    batch_id: str,
    skill_id: str,
    *,
    period: str | None = None,
    role: str | None = None,
    country: str | None = None,
    limit: int = 10,
) -> list[dict[str, Any]]:
    batch = await session.get(MarketBatch, batch_id)
    if batch is None:
        raise ValueError("Extraction batch not found")
    query = (
        select(MarketSkillEvidence, MarketPosting)
        .join(
            MarketPosting,
            (MarketPosting.posting_key == MarketSkillEvidence.posting_key)
            & (MarketPosting.corpus_id == batch.corpus_id),
        )
        .where(MarketSkillEvidence.batch_id == batch_id, MarketSkillEvidence.skill_id == skill_id)
    )
    if period:
        query = query.where(MarketPosting.period == date.fromisoformat(period + "-01"))
    if role:
        query = query.where(MarketPosting.role_family == role)
    if country:
        query = query.where(
            MarketPosting.country.is_(None)
            if country == "Unknown"
            else MarketPosting.country == country
        )
    # One example per distinct posting, not one row per repeated mention.
    seen: set[str] = set()
    output = []
    for evidence, posting in await session.execute(
        query.order_by(MarketPosting.posted_at.desc(), MarketSkillEvidence.start_char)
    ):
        if posting.posting_key in seen:
            continue
        seen.add(posting.posting_key)
        start = max(0, evidence.start_char - 100)
        end = min(len(posting.description_text), evidence.end_char + 100)
        output.append(
            {
                "posting_key": posting.posting_key,
                "title": posting.title,
                "company": posting.company,
                "source_url": posting.source_url,
                "posted_at": posting.posted_at.isoformat(),
                "country": posting.country,
                "role_family": posting.role_family,
                "surface": evidence.surface,
                "start_char": evidence.start_char,
                "end_char": evidence.end_char,
                "excerpt": posting.description_text[start:end],
                "excerpt_start_char": start,
            }
        )
        if len(output) >= limit:
            break
    return output
