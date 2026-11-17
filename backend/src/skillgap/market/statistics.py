"""Posting-level prevalence, explicit denominators, and adjacent-month comparisons."""

import json
import re
from collections import Counter, defaultdict
from datetime import date
from hashlib import sha256
from typing import Any

from sqlalchemy import exists, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from skillgap.database.models import (
    MarketBatch,
    MarketCorpus,
    MarketExtraction,
    MarketPosting,
    MarketSkillEvidence,
    MarketTrendCache,
    Skill,
)


def report_cache_key(
    batch_id: str, role: str | None, country: str | None, minimum_sample: int
) -> str:
    return sha256(json.dumps(
        [batch_id, role, country, minimum_sample], separators=(",", ":")
    ).encode()).hexdigest()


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
    postings_with_skills: dict[str, set[str]] = defaultdict(set)
    unmapped = 0
    for key, skill_id in evidence:
        period = postings.get(key)
        if period is None or key not in completed:
            continue
        if skill_id is None:
            unmapped += 1
            continue
        postings_with_skills[period].add(key)
        per_skill[skill_id][period].add(key)
        occurrences[(skill_id, period)] += 1
    distinct = {
        skill_id: Counter({period: len(keys) for period, keys in by_period.items()})
        for skill_id, by_period in per_skill.items()
    }
    return assemble_statistics(
        periods, totals, processed, distinct, occurrences, unmapped, names,
        Counter({period: len(keys) for period, keys in postings_with_skills.items()}),
        minimum_sample=minimum_sample,
    )


def assemble_statistics(
    periods: list[str],
    totals: Counter[str],
    processed: Counter[str],
    distinct: dict[str, Counter[str]],
    occurrences: Counter[tuple[str, str]],
    unmapped: int,
    names: dict[str, str],
    postings_with_skills: Counter[str],
    *,
    minimum_sample: int = 30,
    kinds: dict[str, str | None] | None = None,
) -> dict[str, Any]:
    """Build the public contract from bounded posting-level aggregates."""
    period_rows = [
        {
            "period": period,
            "total_postings": totals[period],
            "processed_postings": processed[period],
            "postings_without_tracked_skills": processed[period]
            - postings_with_skills[period],
            "without_tracked_skills_pct": round(
                100 * (processed[period] - postings_with_skills[period]) / totals[period], 2
            ) if totals[period] and processed[period] == totals[period] else None,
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
    for skill_id in sorted(distinct):
        values: list[dict[str, Any]] = []
        for index, period in enumerate(periods):
            count = distinct[skill_id][period]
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
                # None for taxonomies before kinds existed; filtering never changes denominators.
                "kind": (kinds or {}).get(skill_id),
                "unique_postings": sum(distinct[skill_id].values()),
                "periods": values,
            }
        )
    skills.sort(key=lambda item: (-item["unique_postings"], item["skill_id"]))
    return {
        "total_postings": sum(totals.values()),
        "processed_postings": sum(processed.values()),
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
    cache_key = report_cache_key(batch_id, role, country, minimum_sample)
    if batch.status == "completed":
        cached = await session.get(MarketTrendCache, cache_key)
        if cached is not None:
            return cached.report
    corpus = await session.get(MarketCorpus, batch.corpus_id)
    if corpus is None:
        raise ValueError("Corpus not found")
    conditions = [MarketPosting.corpus_id == corpus.corpus_id]
    if role:
        conditions.append(MarketPosting.role_family == role)
    if country:
        conditions.append(
            MarketPosting.country.is_(None)
            if country == "Unknown"
            else MarketPosting.country == country
        )
    totals = Counter({
        period.strftime("%Y-%m"): count
        for period, count in await session.execute(
            select(MarketPosting.period, func.count())
            .where(*conditions).group_by(MarketPosting.period)
        )
    })
    processed = Counter({
        period.strftime("%Y-%m"): count
        for period, count in await session.execute(
            select(MarketPosting.period, func.count())
            .join(
                MarketExtraction,
                (MarketExtraction.corpus_id == MarketPosting.corpus_id)
                & (MarketExtraction.posting_key == MarketPosting.posting_key)
                & (MarketExtraction.batch_id == batch_id),
            )
            .where(*conditions).group_by(MarketPosting.period)
        )
    })
    distinct: dict[str, Counter[str]] = defaultdict(Counter)
    occurrences: Counter[tuple[str, str]] = Counter()
    unmapped = 0
    postings_with_skills = Counter({
        period.strftime("%Y-%m"): count
        for period, count in await session.execute(
            select(MarketPosting.period, func.count(func.distinct(MarketSkillEvidence.posting_key)))
            .join(
                MarketSkillEvidence,
                (MarketSkillEvidence.posting_key == MarketPosting.posting_key)
                & (MarketSkillEvidence.batch_id == batch_id),
            )
            .where(MarketSkillEvidence.skill_id.is_not(None), *conditions)
            .group_by(MarketPosting.period)
        )
    })
    for skill_id, period, posting_count, mention_count in await session.execute(
        select(
            MarketSkillEvidence.skill_id,
            MarketPosting.period,
            func.count(func.distinct(MarketSkillEvidence.posting_key)),
            func.count(),
        )
        .join(
            MarketPosting,
            (MarketPosting.posting_key == MarketSkillEvidence.posting_key)
            & (MarketPosting.corpus_id == corpus.corpus_id),
        )
        .where(MarketSkillEvidence.batch_id == batch_id, *conditions)
        .group_by(MarketSkillEvidence.skill_id, MarketPosting.period)
    ):
        if skill_id is None:
            unmapped += mention_count
            continue
        month = period.strftime("%Y-%m")
        distinct[skill_id][month] = posting_count
        occurrences[(skill_id, month)] = mention_count
    skill_rows = list(await session.scalars(
        select(Skill).where(Skill.taxonomy_version == batch.config["taxonomy_version"])
    ))
    names = {row.skill_id: row.name for row in skill_rows}
    kinds = {row.skill_id: row.kind for row in skill_rows}
    parameters = corpus.manifest["parameters"]
    periods = months(
        date.fromisoformat(parameters["start"]), date.fromisoformat(parameters["end_exclusive"])
    )
    report = {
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
        **assemble_statistics(
            periods, totals, processed, distinct, occurrences, unmapped, names,
            postings_with_skills,
            minimum_sample=minimum_sample,
            kinds=kinds,
        ),
    }
    if batch.status == "completed":
        await session.execute(
            insert(MarketTrendCache)
            .values(cache_key=cache_key, batch_id=batch_id, report=report)
            .on_conflict_do_nothing(index_elements=[MarketTrendCache.cache_key])
        )
        await session.flush()
    return report


async def warm_pathway_reports(
    session: AsyncSession, batch_id: str, *, minimum_sample: int = 30
) -> list[str]:
    """Aggregate every role in one pass over a completed batch's evidence."""
    batch = await session.get(MarketBatch, batch_id)
    if batch is None or batch.status != "completed":
        raise ValueError("Choose a completed extraction batch")
    corpus = await session.get(MarketCorpus, batch.corpus_id)
    if corpus is None:
        raise ValueError("Corpus not found")
    base = [MarketPosting.corpus_id == corpus.corpus_id]
    role_period = (MarketPosting.role_family, MarketPosting.period)
    totals: dict[str, Counter[str]] = defaultdict(Counter)
    processed: dict[str, Counter[str]] = defaultdict(Counter)
    with_skills: dict[str, Counter[str]] = defaultdict(Counter)
    distinct: dict[str, dict[str, Counter[str]]] = defaultdict(lambda: defaultdict(Counter))
    occurrences: dict[str, Counter[tuple[str, str]]] = defaultdict(Counter)
    unmapped: Counter[str] = Counter()

    for role, period, count in await session.execute(
        select(*role_period, func.count()).where(*base).group_by(*role_period)
    ):
        totals[role][period.strftime("%Y-%m")] = count
    for role, period, count in await session.execute(
        select(*role_period, func.count())
        .join(MarketExtraction,
              (MarketExtraction.corpus_id == MarketPosting.corpus_id)
              & (MarketExtraction.posting_key == MarketPosting.posting_key)
              & (MarketExtraction.batch_id == batch_id))
        .where(*base).group_by(*role_period)
    ):
        processed[role][period.strftime("%Y-%m")] = count
    for role, period, count in await session.execute(
        select(*role_period, func.count(func.distinct(MarketSkillEvidence.posting_key)))
        .join(MarketSkillEvidence,
              (MarketSkillEvidence.posting_key == MarketPosting.posting_key)
              & (MarketSkillEvidence.batch_id == batch_id))
        .where(MarketSkillEvidence.skill_id.is_not(None), *base)
        .group_by(*role_period)
    ):
        with_skills[role][period.strftime("%Y-%m")] = count
    for role, period, skill_id, posting_count, mention_count in await session.execute(
        select(*role_period, MarketSkillEvidence.skill_id,
               func.count(func.distinct(MarketSkillEvidence.posting_key)), func.count())
        .join(MarketSkillEvidence,
              (MarketSkillEvidence.posting_key == MarketPosting.posting_key)
              & (MarketSkillEvidence.batch_id == batch_id))
        .where(*base).group_by(*role_period, MarketSkillEvidence.skill_id)
    ):
        if skill_id is None:
            unmapped[role] += mention_count
            continue
        month = period.strftime("%Y-%m")
        distinct[role][skill_id][month] = posting_count
        occurrences[role][(skill_id, month)] = mention_count
    skill_rows = list(await session.scalars(
        select(Skill).where(Skill.taxonomy_version == batch.config["taxonomy_version"])
    ))
    names = {row.skill_id: row.name for row in skill_rows}
    kinds = {row.skill_id: row.kind for row in skill_rows}
    parameters = corpus.manifest["parameters"]
    periods = months(
        date.fromisoformat(parameters["start"]), date.fromisoformat(parameters["end_exclusive"])
    )
    for role in sorted(totals):
        report = {
            "corpus_id": corpus.corpus_id,
            "batch_id": batch_id,
            "batch_status": batch.status,
            "extraction_config": batch.config,
            "source_url": corpus.manifest["source_url"],
            "source_version": corpus.manifest["source_version"],
            "filters": {"role": role, "country": None},
            "data_start": parameters["start"],
            "data_end_exclusive": parameters["end_exclusive"],
            "limitations": corpus.manifest["limitations"],
            **assemble_statistics(
                periods, totals[role], processed[role], distinct[role],
                occurrences[role], unmapped[role], names, with_skills[role],
                minimum_sample=minimum_sample,
                kinds=kinds,
            ),
        }
        await session.execute(
            insert(MarketTrendCache)
            .values(
                cache_key=report_cache_key(batch_id, role, None, minimum_sample),
                batch_id=batch_id,
                report=report,
            )
            .on_conflict_do_nothing(index_elements=[MarketTrendCache.cache_key])
        )
    await session.flush()
    return sorted(totals)


_WHITESPACE = re.compile(r"\s")


def excerpt_bounds(
    text: str, start_char: int, end_char: int, radius: int = 100
) -> tuple[int, int]:
    """A window around a match that never starts or ends in the middle of a word."""
    start = max(0, start_char - radius)
    end = min(len(text), end_char + radius)
    if start > 0 and not text[start - 1].isspace():
        gap = _WHITESPACE.search(text, start, start_char)
        start = gap.end() if gap else start_char
    if end < len(text) and not text[end].isspace():
        gaps = list(_WHITESPACE.finditer(text, end_char, end))
        end = gaps[-1].start() if gaps else end_char
    return start, end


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
    matching_mention = exists(
        select(MarketSkillEvidence.evidence_id).where(
            MarketSkillEvidence.batch_id == batch_id,
            MarketSkillEvidence.skill_id == skill_id,
            MarketSkillEvidence.posting_key == MarketPosting.posting_key,
        )
    )
    query = select(MarketPosting).where(
        MarketPosting.corpus_id == batch.corpus_id, matching_mention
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
    postings = list(await session.scalars(
        query.order_by(MarketPosting.posted_at.desc(), MarketPosting.posting_key).limit(limit)
    ))
    if not postings:
        return []
    mentions = await session.scalars(
        select(MarketSkillEvidence)
        .where(
            MarketSkillEvidence.batch_id == batch_id,
            MarketSkillEvidence.skill_id == skill_id,
            MarketSkillEvidence.posting_key.in_([posting.posting_key for posting in postings]),
        )
        .order_by(
            MarketSkillEvidence.posting_key,
            MarketSkillEvidence.start_char,
            MarketSkillEvidence.evidence_id,
        )
    )
    first_mentions: dict[str, MarketSkillEvidence] = {}
    for mention in mentions:
        first_mentions.setdefault(mention.posting_key, mention)
    output = []
    for posting in postings:
        evidence = first_mentions[posting.posting_key]
        text = posting.description_text
        start, end = excerpt_bounds(text, evidence.start_char, evidence.end_char)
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
                "excerpt": text[start:end],
                "excerpt_start_char": start,
                "excerpt_has_more_before": start > 0,
                "excerpt_has_more_after": end < len(text),
            }
        )
    return output
