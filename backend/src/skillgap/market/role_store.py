"""Persist role assignments and derive per-role profiles from a batch's skill sets."""

from collections import Counter, defaultdict
from datetime import UTC, datetime
from itertools import batched
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from skillgap.database.models import (
    MarketBatch,
    MarketPosting,
    MarketPostingRole,
    MarketPostingSkillSet,
    MarketRoleProfile,
    MarketRoleVersion,
    Skill,
)
from skillgap.market.roles import (
    JOBBERT_MARGIN,
    MIN_ROLE_POSTINGS,
    ROLE_ALGORITHM,
    ROLE_BY_ID,
    ROLES,
    Encoder,
    assign_roles,
    role_version,
)
from skillgap.market.skill_sets import ensure_skill_sets
from skillgap.market.statistics import assemble_statistics, trend_report


async def store_roles(
    session: AsyncSession, corpus_id: str, encoder: Encoder | None, model_revision: str | None,
) -> dict[str, Any]:
    """Assign every posting in the corpus a role (or none) under one new role version."""
    version = role_version(model_revision)
    if await session.get(MarketRoleVersion, (version, corpus_id)) is not None:
        raise ValueError(f"{version} is already stored for this corpus")
    postings = (await session.execute(
        select(MarketPosting.posting_key, MarketPosting.title, MarketPosting.role_family)
        .where(MarketPosting.corpus_id == corpus_id)
    )).all()
    if not postings:
        raise ValueError("Import the corpus before assigning roles")
    assigned = assign_roles(((title, family) for _, title, family in postings), encoder)
    rows = [
        {"corpus_id": corpus_id, "posting_key": key, "role_version": version,
         **assigned[(title, family)]}
        for key, title, family in postings
    ]
    for chunk in batched(rows, 5000):
        await session.execute(insert(MarketPostingRole).values(list(chunk)))
    methods = Counter(row["method"] for row in rows)
    summary = {
        "postings": len(rows),
        "distinct_titles": len(assigned),
        "by_method": dict(methods),
        "by_role": dict(Counter(row["role_id"] or "family_only" for row in rows)),
        "by_seniority": dict(Counter(row["seniority"] for row in rows)),
    }
    session.add(MarketRoleVersion(
        role_version=version, corpus_id=corpus_id, created_at=datetime.now(UTC),
        definition={"algorithm": ROLE_ALGORITHM, "model_revision": model_revision,
                    "margin": JOBBERT_MARGIN, "roles": [role.role_id for role in ROLES]},
        summary=summary,
    ))
    await session.commit()
    return {"role_version": version, **summary}


async def active_role_version(session: AsyncSession, corpus_id: str) -> str | None:
    version: str | None = await session.scalar(
        select(MarketRoleVersion.role_version)
        .where(MarketRoleVersion.corpus_id == corpus_id)
        .order_by(MarketRoleVersion.created_at.desc()).limit(1)
    )
    return version


async def ensure_role_profiles(session: AsyncSession, batch_id: str) -> str | None:
    """Build per-role monthly counts for the batch's active role version; returns the version."""
    batch = await session.get(MarketBatch, batch_id)
    if batch is None:
        raise ValueError("Extraction batch not found")
    version = await active_role_version(session, batch.corpus_id)
    if version is None:
        return None
    exists = await session.scalar(
        select(func.count()).select_from(MarketRoleProfile)
        .where(MarketRoleProfile.batch_id == batch_id, MarketRoleProfile.role_version == version)
    )
    if exists:
        return version
    await ensure_skill_sets(session, batch_id)
    sets, roles = MarketPostingSkillSet, MarketPostingRole
    joined = (
        (roles.corpus_id == batch.corpus_id) & (roles.posting_key == sets.posting_key)
        & (roles.role_version == version)
    )
    totals = await session.execute(
        select(roles.role_id, sets.period, func.count(),
               func.count().filter(func.cardinality(sets.skill_ids) > 0))
        .join(roles, joined)
        .where(sets.batch_id == batch_id, roles.role_id.is_not(None))
        .group_by(roles.role_id, sets.period)
    )
    member = func.unnest(sets.skill_ids).table_valued("id").render_derived(name="member")
    counts: dict[tuple[str, Any], dict[str, int]] = defaultdict(dict)
    for role_id, period, skill_id, count in await session.execute(
        select(roles.role_id, sets.period, member.c.id, func.count())
        .select_from(sets).join(roles, joined).join(member, member.c.id.is_not(None))
        .where(sets.batch_id == batch_id, roles.role_id.is_not(None))
        .group_by(roles.role_id, sets.period, member.c.id)
    ):
        counts[(role_id, period)][skill_id] = count
    for role_id, period, total, with_skills in totals:
        session.add(MarketRoleProfile(
            batch_id=batch_id, role_version=version, role_id=role_id, period=period,
            total_postings=total, postings_with_skills=with_skills,
            skill_counts=counts.get((role_id, period), {}),
        ))
    await session.commit()
    return version


async def role_catalogue(session: AsyncSession, batch_id: str) -> dict[str, Any]:
    """Every role in the active version with its pooled postings and whether it has a profile."""
    version = await ensure_role_profiles(session, batch_id)
    pooled: Counter[str] = Counter()
    if version:
        for role_id, total in await session.execute(
            select(MarketRoleProfile.role_id, func.sum(MarketRoleProfile.total_postings))
            .where(MarketRoleProfile.batch_id == batch_id,
                   MarketRoleProfile.role_version == version)
            .group_by(MarketRoleProfile.role_id)
        ):
            pooled[role_id] = int(total)
    return {
        "role_version": version,
        "minimum_postings": MIN_ROLE_POSTINGS,
        "roles": [
            {"role_id": role.role_id, "family": role.family, "name": role.name,
             "postings": pooled[role.role_id],
             "has_profile": pooled[role.role_id] >= MIN_ROLE_POSTINGS}
            for role in ROLES
        ] if version else [],
        "note": "Roles come from job titles automatically and have not yet been checked "
                "against a reviewed sample.",
    }


async def role_trend(session: AsyncSession, batch_id: str, role_id: str) -> dict[str, Any]:
    """A monthly report for one role, in the same shape as statistics.trend_report."""
    role = ROLE_BY_ID.get(role_id)
    if role is None:
        raise ValueError("Unknown role")
    version = await ensure_role_profiles(session, batch_id)
    if version is None:
        raise ValueError("Roles have not been assigned for this corpus yet")
    family = await trend_report(session, batch_id, role=role.family)
    await session.commit()
    rows = list(await session.scalars(
        select(MarketRoleProfile).where(
            MarketRoleProfile.batch_id == batch_id, MarketRoleProfile.role_version == version,
            MarketRoleProfile.role_id == role_id)
    ))
    periods = [row["period"] for row in family["periods"]]
    totals = Counter({row.period.strftime("%Y-%m"): row.total_postings for row in rows})
    with_skills = Counter({row.period.strftime("%Y-%m"): row.postings_with_skills for row in rows})
    distinct: dict[str, Counter[str]] = defaultdict(Counter)
    for row in rows:
        for skill_id, count in row.skill_counts.items():
            distinct[skill_id][row.period.strftime("%Y-%m")] = count
    skills = list(await session.scalars(
        select(Skill).where(
            Skill.taxonomy_version == family["extraction_config"]["taxonomy_version"])
    ))
    return {
        **{key: family[key] for key in (
            "corpus_id", "batch_id", "batch_status", "extraction_config", "source_url",
            "source_version", "data_start", "data_end_exclusive", "limitations")},
        "filters": {"role": role.family, "country": None, "target_role": role_id},
        "role_version": version,
        **assemble_statistics(
            periods, totals, totals, distinct, Counter(), 0,
            {row.skill_id: row.name for row in skills}, with_skills,
            kinds={row.skill_id: row.kind for row in skills},
        ),
    }
